# SPDX-License-Identifier: GPL-3.0-or-later
"""The stick an archiso image runs from is never offered for erasing.

Copied into upstream's tests/ by the PKGBUILD, next to the tests of the disk
page this belongs to.
"""
import importlib.util
import json
import pathlib
import sys
import types

import pytest

ROOT = pathlib.Path(__file__).parent.parent
MODULES = ROOT / "usr/lib/calamares/modules"
sys.path.insert(0, str(MODULES / "rayedisk"))
import rayedisk_core as core  # noqa: E402
import rayedisk_live as live  # noqa: E402
import rayedisk_probe as probe  # noqa: E402

GIB = core.GIB
STAMP = "2026-12-22-20-15-00-00"
# what the boot menu of the image passes
IMAGE = f"archisobasedir=raye archisosearchuuid={STAMP} quiet loglevel=3"


def device(path, kind, size, children=(), mounts=(), **more):
    found = {"path": path, "type": kind, "size": size, "model": "Disk", "rm": False, "tran": "sata",
             "fstype": None, "label": None, "uuid": None, "partuuid": None,
             "mountpoints": list(mounts) or [None], "log-sec": 512, "children": list(children)}
    found.update(more)
    return found


def stick(path="/dev/sdb", mounts=(), uuid=STAMP, fstype="iso9660", **more):
    """A stick the image was written to: the disk and its first partition both
    carry the name of the image."""
    more = {"rm": True, "tran": "usb", **more}
    whole = uuid if fstype == "iso9660" else None
    first = device(path + "1", "part", 4 * GIB, fstype=fstype, uuid=uuid, label="RAYE", mounts=mounts, tran=None)
    return device(path, "disk", 16 * GIB, [first], uuid=whole, fstype=fstype if whole else None, **more)


def empty(path="/dev/sda", **more):
    return device(path, "disk", 256 * GIB, **more)


def table(node):
    return json.dumps({"partitiontable": {
        "label": "dos", "id": "X", "device": node, "unit": "sectors", "sectorsize": 512,
        "partitions": [{"node": node + "1", "start": 64, "size": 8000000, "type": "0"}]}})


def commands(tree):
    """Answers the commands the disk page asks, for made-up disks."""
    sizes = {d["path"]: d["size"] for d in tree}
    split = {d["path"] for d in tree if d["children"]}

    def run(argv, timeout=60):
        tool, last = argv[0], argv[-1]
        if tool == "lsblk":
            return 0, json.dumps({"blockdevices": tree})
        if tool == "sfdisk":
            return (0, table(last)) if last in split else (1, "")
        if tool == "wipefs":
            return 0, '{"signatures": []}'
        if tool == "udevadm":
            return 0, f"ID_SERIAL=S-{last}\nID_MODEL=Disk\n"
        if tool == "blockdev":
            return 0, str(sizes[last])
        if tool.endswith("raye-preflight"):
            return 0, ""
        return 1, ""
    return run


@pytest.fixture
def page(monkeypatch, tmp_path):
    """What the disk page is given for these disks and this kernel line."""
    def shown(tree, cmdline=IMAGE):
        path = tmp_path / "cmdline"
        path.write_text(cmdline + "\n")
        monkeypatch.setattr(live, "CMDLINE", str(path))
        monkeypatch.setattr(live.read_cmdline, "__defaults__", (str(path),))
        firmware, disks = probe.read_machine(run=commands(tree), look=False)
        return {d["node"]: d for d in core.report("efi", disks)["disks"]}
    return shown


def refused(disk):
    return disk["live"] is True and disk["blocked"] == "live" and disk["options"] == []


def test_a_mounted_stick_is_refused_and_the_disk_is_offered(page):
    disks = page([empty(), stick(mounts=["/run/archiso/bootmnt"])])
    assert refused(disks["/dev/sdb"])
    assert disks["/dev/sda"]["blocked"] == ""
    assert {"mode": "erase"} in disks["/dev/sda"]["options"]


@pytest.mark.parametrize("where", sorted(live.MOUNTS))
def test_every_mount_of_archiso_counts_whatever_the_kernel_line_says(page, where):
    # the names do not match and it is not a USB disk: only the mount tells
    odd = stick("/dev/sdc", mounts=[where], uuid="ANOTHER", rm=False, tran="sata")
    assert refused(page([empty(), odd])["/dev/sdc"])
    assert refused(page([empty(), odd], cmdline="quiet")["/dev/sdc"])


def test_a_stick_unmounted_after_the_copy_to_memory_is_refused(page):
    """copytoram=auto, what archiso does on its own with enough memory."""
    disks = page([empty(), stick()])
    assert refused(disks["/dev/sdb"])
    assert disks["/dev/sda"]["blocked"] == ""


def test_the_stick_is_known_by_its_name_when_it_does_not_look_like_a_stick(page):
    disks = page([empty(), stick("/dev/sdc", rm=False, tran="sata")])
    assert refused(disks["/dev/sdc"])
    assert disks["/dev/sda"]["blocked"] == ""


def test_the_order_of_the_disks_does_not_matter(page):
    disks = page([stick("/dev/sda"), empty("/dev/sdb")])
    assert refused(disks["/dev/sda"])
    assert disks["/dev/sdb"]["blocked"] == ""


def test_another_stick_can_be_chosen_when_the_medium_is_known(page):
    other = empty("/dev/sdc", rm=True, tran="usb")
    disks = page([stick(), other])
    assert refused(disks["/dev/sdb"])
    assert disks["/dev/sdc"]["blocked"] == ""


def test_a_stick_made_by_copying_files_is_refused_with_everything_like_it(page):
    """Its FAT partition has a name of its own, and nothing is mounted."""
    copied = stick("/dev/sdb", uuid="1234-ABCD", fstype="vfat")
    other = empty("/dev/sdc", rm=True, tran="usb")
    disks = page([empty(), copied, other])
    assert refused(disks["/dev/sdb"])
    assert refused(disks["/dev/sdc"]), "nothing says which of the two it is"
    assert disks["/dev/sda"]["blocked"] == "", "a built-in disk is still offered"


def test_a_memory_card_is_told_from_built_in_storage(page):
    card = stick("/dev/mmcblk0", uuid="1234-ABCD", fstype="vfat", rm=False, tran="mmc")
    assert refused(page([empty(), card])["/dev/mmcblk0"])
    soldered = empty("/dev/mmcblk1", tran="mmc")
    boot = device("/dev/mmcblk1boot0", "disk", 4 * core.MIB)
    disks = page([soldered, boot, card])
    assert refused(disks["/dev/mmcblk0"])
    assert disks["/dev/mmcblk1"]["blocked"] == ""


def test_a_dvd_is_the_medium_and_the_usb_disks_stay_available(page):
    dvd = device("/dev/sr0", "rom", 4 * GIB, uuid=STAMP, fstype="iso9660", rm=True)
    disks = page([dvd, empty("/dev/sdb", rm=True, tran="usb")])
    assert "/dev/sr0" not in disks, "a DVD drive is not a disk to install on"
    assert disks["/dev/sdb"]["blocked"] == ""


def test_an_image_started_from_a_file_refuses_the_disk_that_holds_it(page):
    loop = device("/dev/loop0", "loop", 4 * GIB, uuid=STAMP, mounts=["/run/archiso/bootmnt"])
    holder = stick("/dev/sdc", uuid="AAAA-BBBB", fstype="ext4", mounts=["/run/archiso/img_dev"],
                   rm=False, tran="sata")
    assert refused(page([loop, holder, empty()])["/dev/sdc"])


@pytest.mark.parametrize("line", [
    "img_dev=/dev/disk/by-uuid/AAAA-BBBB img_loop=/raye.iso",
    "img_dev=UUID=AAAA-BBBB img_loop=/raye.iso",
    "img_dev=/dev/sdc1 img_loop=/raye.iso",
    "img_label=RAYE img_loop=/raye.iso",
    "archisolabel=RAYE",
    "archisodevice=/dev/disk/by-label/RAYE",
    'archisodevice="LABEL=RAYE"',
])
def test_every_way_the_kernel_line_names_the_disk(page, line):
    holder = stick("/dev/sdc", uuid="AAAA-BBBB", fstype="ext4", rm=False, tran="sata")
    disks = page([empty(), holder], cmdline=f"archisobasedir=raye {line}")
    assert refused(disks["/dev/sdc"])
    assert disks["/dev/sda"]["blocked"] == ""


def test_names_with_spaces_are_read_the_way_udev_writes_them():
    params = live.parameters(r"archisodevice=/dev/disk/by-label/RAYE\x20LINUX")
    assert ("label", "RAYE LINUX") in live.names(params)


def test_a_link_to_the_disk_is_followed(page):
    params = {"archisodevice": "/dev/disk/by-id/usb-Stick-part1"}
    assert ("path", "/dev/sdb1") in live.names(params, resolve=lambda path: "/dev/sdb1")


def test_a_start_over_the_network_refuses_nothing(page):
    line = "archisobasedir=raye archiso_http_srv=http://192.0.2.1/"
    disks = page([empty(), empty("/dev/sdb", rm=True, tran="usb")], cmdline=line)
    assert [d["blocked"] for d in disks.values()] == ["", ""]


def test_a_system_that_is_not_an_archiso_image_is_left_to_upstreams_rules(page):
    assert page([stick()], cmdline="root=UUID=1234 quiet")["/dev/sdb"]["live"] is False


def test_the_job_reads_the_disks_the_same_way():
    """The disk job looks again right before it writes, with read_machine."""
    text = (MODULES / "rayedisk/main.py").read_text()
    assert "read_machine(" in text


def test_the_boot_loader_job_knows_the_stick_too(monkeypatch):
    folder = MODULES / "bootloader"
    fake = types.ModuleType("libcalamares")
    fake.utils = types.SimpleNamespace(debug=lambda *a: None, warning=lambda *a: None)
    fake.job = types.SimpleNamespace(working_path=str(folder), configuration={})
    monkeypatch.setitem(sys.modules, "libcalamares", fake)
    spec = importlib.util.spec_from_file_location("raye_bootloader_archiso", folder / "main.py")
    job = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(job)
    assert live.MOUNTS <= set(job.LIVE_MOUNTS)

    tree = [empty(), stick()]

    def run(argv, **_):
        if argv[0] == "lsblk" and "--json" in argv:
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"blockdevices": tree}))
        return types.SimpleNamespace(returncode=1, stdout="")
    monkeypatch.setattr(job.subprocess, "run", run)
    monkeypatch.setattr(job.rayedisk_live, "read_cmdline", lambda: IMAGE)
    assert job.detect_live_disks() == {"/dev/sdb"}
    with pytest.raises(job.BootloaderError) as error:
        job.check_target_disk("efi", None, [{"mountPoint": "/boot/efi", "device": "/dev/sdb1"}],
                              "/boot/efi", job.detect_live_disks())
    assert "live USB disk /dev/sdb" in error.value.details
