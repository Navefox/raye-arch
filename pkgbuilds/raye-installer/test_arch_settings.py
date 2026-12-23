# SPDX-License-Identifier: GPL-3.0-or-later
"""The settings of Raye Setup on Arch: every step exists, has what it reads
and calls, and comes after the ones it needs. Calamares only finds out about
most of this in the middle of an install, or not at all."""
import grp
import pathlib
import pwd
import re

import pytest
import yaml

ROOT = pathlib.Path(__file__).parent.parent
ETC = ROOT / "etc/calamares"
OURS = ROOT / "usr/lib/calamares/modules"
STOCK = pathlib.Path("/usr/lib/calamares/modules")
SETTINGS = yaml.safe_load((ETC / "settings.conf").read_text())
INSTANCES = {f"{i['module']}@{i['id']}": i for i in SETTINGS["instances"]}
SHOWN = [step for part in SETTINGS["sequence"] for step in part.get("show", [])]
RUN = [step for part in SETTINGS["sequence"] for step in part.get("exec", [])]


def conf(step):
    name = INSTANCES[step]["config"] if step in INSTANCES else step + ".conf"
    return ETC / "modules" / name


def read(name):
    return yaml.safe_load((ETC / "modules" / name).read_text())


def module(step):
    """module.desc of a step: Raye's own folder is searched first."""
    name = step.split("@")[0]
    for folder in (OURS, STOCK):
        if (folder / name / "module.desc").is_file():
            return yaml.safe_load((folder / name / "module.desc").read_text())
    return None


def test_raye_s_own_jobs_are_found_first():
    assert SETTINGS["modules-search"] == ["/usr/lib/raye/calamares/modules", "local"]


@pytest.mark.skipif(not STOCK.is_dir(), reason="Calamares is not installed")
@pytest.mark.parametrize("step", SHOWN + RUN)
def test_every_step_is_a_module_calamares_can_load(step):
    found = module(step)
    assert found, f"no module for {step}"
    if step in SHOWN:
        assert found["type"] in ("view", "viewmodule")
    earlier = [s.split("@")[0] for s in (SHOWN + RUN)[:(SHOWN + RUN).index(step)]]
    for needed in found.get("requiredModules") or []:
        assert needed in earlier, f"Calamares does not start: {step} needs {needed} before it"
    if not found.get("noconfig") and not (OURS / step).is_dir():
        assert conf(step).is_file(), f"{step} has no settings"


def test_every_named_instance_is_used_and_has_settings():
    for step in INSTANCES:
        assert step in SHOWN + RUN
        assert conf(step).is_file()


@pytest.mark.parametrize("step", [s for s in SHOWN if s.startswith("notesqml@")])
def test_raye_s_pages_are_there(step):
    page = yaml.safe_load(conf(step).read_text())["qmlFilename"]
    assert (ETC / "branding/raye" / f"{page}.qml").is_file()


@pytest.mark.parametrize("step", [s for s in RUN if s.startswith("shellprocess@")])
def test_every_script_is_shipped_and_can_run(step):
    settings = yaml.safe_load(conf(step).read_text())
    assert settings["dontChroot"] is True, "they are programs of the live system"
    for line in settings["script"]:
        program = line.lstrip("-").split()[0]
        # every helper moves to /usr/lib/raye when the package is made
        name = program.replace("/usr/libexec/", "/usr/lib/raye/")
        assert name.startswith("/usr/lib/raye/")
        file = ROOT / "usr/libexec" / pathlib.Path(name).name
        assert file.is_file() and file.stat().st_mode & 0o111
        assert line.split()[-1] == "${ROOT}"


@pytest.mark.parametrize("first,then,why", [
    ("rayedisk", "mount", "the partitions have to be there"),
    ("mount", "unpackfs", "or the copy lands in memory"),
    ("unpackfs", "shellprocess@raye_prepare", "it works on the copy"),
    ("unpackfs", "fstab", "the copy would replace it"),
    ("unpackfs", "machineid", "the copy would replace it"),
    ("shellprocess@raye_prepare", "localecfg", "it turns on a line of the list of languages"),
    ("localeq", "localecfg", "it writes the locale that was chosen"),
    ("usersq", "rayesetupchoices", "it writes in the person's home"),
    ("hwclock", "rayesetupchoices", "it may put the clock back on local time"),
    ("grubcfg", "shellprocess@raye_finish", "it completes that file"),
    ("keyboardq", "shellprocess@raye_finish", "it checks the console keymap"),
    ("keyboardq", "initcpio", "the keymap is in the start-up image"),
    ("machineid", "initcpio", "so is the identity"),
    ("shellprocess@raye_finish", "initcpio", "archiso's hooks have to be gone"),
    ("initcpio", "bootloader", "the menu only lists a start-up image that exists"),
    ("bootloader", "shellprocess@logs", "the log is kept once all is done"),
])
def test_the_order_of_the_steps(first, then, why):
    assert RUN.index(first) < RUN.index(then), why


def test_the_disk_is_let_go_last():
    assert RUN[0] == "rayedisk" and RUN[-1] == "umount"
    assert read("umount.conf")["emergency"] is True


def test_the_efi_partition_is_for_root_alone():
    options = {o["filesystem"]: o["options"] for o in read("mount.conf")["mountOptions"]}
    assert "umask=0077" in options["efi"]


def test_what_grub_needs_inside_the_new_system():
    mounts = {m["mountPoint"]: m for m in read("mount.conf")["extraMounts"]}
    assert {"/proc", "/sys", "/dev", "/run", "/run/udev"} <= set(mounts)
    assert mounts["/sys/firmware/efi/efivars"]["efi"] is True, "a PC without UEFI has none"


def test_the_copy_is_the_image_and_not_the_running_session():
    entries = read("unpackfs.conf")["unpack"]
    assert [(e["source"], e["sourcefs"], e["destination"]) for e in entries] == \
        [("/run/archiso/airootfs", "file", "")]


def test_nobody_gets_in_without_the_password():
    users = read("usersq.conf")
    assert users["doAutologin"] is False and users["setRootPassword"] is False
    assert users["sudoersGroup"] == "wheel"
    assert "nopasswd_group" not in users["user"]


@pytest.mark.skipif(not STOCK.is_dir(), reason="Calamares is not installed")
def test_a_name_that_is_taken_is_refused_on_the_page():
    taken = {g.gr_name for g in grp.getgrall() if g.gr_gid < 1000} | \
        {p.pw_name for p in pwd.getpwall() if p.pw_uid < 1000}
    assert taken - set(read("usersq.conf")["user"]["forbidden_names"]) == set()


def test_nothing_of_ubuntu_is_left_in_the_settings():
    for file in [ETC / "settings.conf"] + [conf(s) for s in SHOWN + RUN if conf(s).is_file()]:
        for line in file.read_text().splitlines():
            code = line.split("#")[0]
            assert not re.search(r"casper|/cdrom|\bapt\b|dpkg|ubuntu|initramfs-tools", code, re.I), \
                f"{file.name}: {line}"
