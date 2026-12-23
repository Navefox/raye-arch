# SPDX-License-Identifier: GPL-3.0-or-later
"""Which disks the running system was started from, on an archiso image.

Setup must never offer the USB stick it runs from. Looking at what is mounted
is not enough on archiso: when there is memory to spare it copies the system
to RAM and unmounts the stick (copytoram=auto), and the stick then looks like
any other disk. So the disks are also compared with what the kernel command
line says the system was started from.

A stick made by copying the files of the image, instead of writing the image,
does not carry the name the command line gives. When the medium can't be found
at all, every disk that can be unplugged is taken for it: a disk that is
wrongly refused can be tried again, one that is wrongly erased can't.
"""
import os
import re
import shlex

# Where archiso mounts the medium, the disk that holds the image file when it
# was started from one, and the disk that keeps the changes of the session.
MOUNTS = frozenset({"/run/archiso/bootmnt", "/run/archiso/img_dev", "/run/archiso/cowspace"})

FOLDER = "/run/archiso"
CMDLINE = "/proc/cmdline"

# Kernel parameters of archiso that name a device, and how.
DEVICE_KEYS = ("archisodevice", "img_dev", "cow_device")
LABEL_KEYS = ("archisolabel", "img_label", "cow_label")
UUID_KEYS = ("archisosearchuuid",)
# Started over the network: there is no medium in this computer.
NETWORK_KEYS = ("archiso_http_srv", "archiso_nfs_srv", "archiso_nbd_srv")

# lsblk's name for each way of naming a device
TAGS = {"UUID": "uuid", "LABEL": "label", "PARTUUID": "partuuid"}
LINKS = {"by-uuid": "uuid", "by-label": "label", "by-partuuid": "partuuid"}


def read_cmdline(path=CMDLINE):
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read()
    except OSError:
        return ""


def parameters(cmdline):
    """{key: value} of the kernel command line, the last one wins as in archiso."""
    # Double quotes are the only thing the kernel treats specially: a backslash
    # belongs to the value.
    reader = shlex.shlex(cmdline, posix=True)
    reader.whitespace_split = True
    reader.quotes, reader.escape, reader.commenters = '"', "", ""
    try:
        words = list(reader)
    except ValueError:
        words = cmdline.split()
    return dict(word.split("=", 1) for word in words if "=" in word)


def _unescape(name):
    r"""udev writes the odd characters of a link's name as \x20."""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda found: chr(int(found.group(1), 16)), name)


def names(params, resolve=os.path.realpath):
    """{(field of lsblk, value)} of every device the command line names."""
    found = {("uuid", params[key]) for key in UUID_KEYS if params.get(key)}
    found |= {("label", params[key]) for key in LABEL_KEYS if params.get(key)}
    for key in DEVICE_KEYS:
        value = params.get(key, "")
        tag, sep, name = value.partition("=")
        if sep and tag.upper() in TAGS:
            found.add((TAGS[tag.upper()], name.strip('"')))
        elif value.startswith("/dev/"):
            folder, _, name = value.rpartition("/")
            kind = LINKS.get(folder.rpartition("/")[2])
            if kind:
                found.add((kind, _unescape(name)))
            found.add(("path", value))
            found.add(("path", resolve(value)))
    return found


def family(device):
    """A device of lsblk's tree and everything below it, at any depth."""
    yield device
    for child in device.get("children") or []:
        yield from family(child)


def _is_named(device, wanted):
    return any(str(device.get(field) or "").casefold() == value.casefold() for field, value in wanted)


def _is_mounted(device):
    return bool(MOUNTS & {m for m in device.get("mountpoints") or [] if m})


def _can_be_unplugged(blk, paths):
    if blk.get("rm") or blk.get("tran") == "usb":
        return True
    # A memory card in a built-in reader is not marked removable. The storage
    # soldered into small laptops has the same name, plus its boot areas.
    return blk["path"].startswith("/dev/mmcblk") and blk["path"] + "boot0" not in paths


def live_disks(tree, cmdline=None, folder=FOLDER, resolve=os.path.realpath):
    """The paths of the disks this system was started from.

    tree: "blockdevices" of lsblk --json, with PATH, TYPE, RM, TRAN, LABEL,
    UUID, PARTUUID and MOUNTPOINTS.
    """
    params = parameters(read_cmdline() if cmdline is None else cmdline)
    archiso = os.path.isdir(folder) or any(key.startswith("archiso") for key in params)
    if not archiso:
        return set()
    wanted = names(params, resolve)
    found = {blk["path"] for blk in tree
             if any(_is_mounted(d) or _is_named(d, wanted) for d in family(blk))}
    # An image started from a file shows up as a loop device: that is not the
    # disk the file is on.
    real = {blk["path"] for blk in tree if blk.get("type") in ("disk", "rom")}
    if found & real or any(params.get(key) for key in NETWORK_KEYS):
        return found
    paths = {blk["path"] for blk in tree}
    return found | {blk["path"] for blk in tree
                    if blk.get("type") == "disk" and _can_be_unplugged(blk, paths)}
