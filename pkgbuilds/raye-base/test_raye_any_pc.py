# SPDX-License-Identifier: GPL-3.0-or-later
"""raye-any-pc.conf: the drivers of all disks and keyboards are in the start-up
image, whatever this PC uses. mkinitcpio reads the file with bash."""
import subprocess
from pathlib import Path

FILE = Path(__file__).with_name("raye-any-pc.conf")
ARCH = "base systemd autodetect microcode modconf kms keyboard sd-vconsole block filesystems fsck"


def hooks(given):
    done = subprocess.run(["bash", "-euc", f'HOOKS=({given}); source "$1"; echo "${{HOOKS[@]}}"', "-", str(FILE)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_disks_and_keyboards_come_before_autodetect():
    assert hooks(ARCH) == ("base systemd keyboard block autodetect microcode modconf kms "
                           "sd-vconsole filesystems fsck")


def test_what_someone_chose_stays():
    mine = "base udev keyboard autodetect modconf block encrypt filesystems"
    assert hooks(mine) == "base udev keyboard block autodetect modconf encrypt filesystems"
    assert hooks("base systemd autodetect filesystems") == "base systemd autodetect filesystems"


def test_nothing_to_do_without_autodetect():
    live = "base udev microcode modconf kms plymouth archiso block filesystems keyboard"
    assert hooks(live) == live


def test_read_twice_is_the_same():
    assert hooks(hooks(ARCH)) == hooks(ARCH)
