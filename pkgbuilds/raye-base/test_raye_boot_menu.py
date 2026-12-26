# SPDX-License-Identifier: GPL-3.0-or-later
"""raye-boot-menu: the loader is renewed before the menu, only when it is
Raye's and from another GRUB, and never written over in place."""
import os
import pathlib
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).with_name("raye-boot-menu")
OWN = "boot/efi/EFI/Raye/grubx64.efi"
FALLBACK = "boot/efi/EFI/BOOT/BOOTX64.EFI"
# what grub-install does: the modules go away first, the loader comes last
INSTALL = """
for a; do case $a in --efi-directory=*) esp=${a#*=} ;; esac; done
rm -rf "$RAYE_ROOT/boot/grub/x86_64-efi"; mkdir "$RAYE_ROOT/boot/grub/x86_64-efi"
cat "$RAYE_ROOT/boot/efi/EFI/Raye/grubx64.efi" >> "$RAYE_ROOT/meanwhile"
mkdir -p "$esp/EFI/Raye"; printf 'new loader' > "$esp/EFI/Raye/grubx64.efi"
"""


class World:
    def __init__(self, tmp_path):
        self.root = tmp_path / "root"
        self.bin = tmp_path / "bin"
        self.log = tmp_path / "log"
        self.write("boot/grub/grub.cfg", "old menu")
        self.write("usr/lib/grub/x86_64-efi/normal.mod", "new")
        self.write("usr/lib/grub/x86_64-efi/ext2.mod", "new")
        self.write("usr/lib/grub/x86_64-efi/hexdump.mod", "new")
        self.write("boot/grub/x86_64-efi/normal.mod", "old")
        self.write(OWN, "old loader")
        self.write(FALLBACK, "old loader")
        self.program("grub-install", INSTALL)
        self.program("update-grub")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read(self, name):
        return (self.root / name).read_text()

    def program(self, name, body="true"):
        self.bin.mkdir(exist_ok=True)
        (self.bin / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "{self.log}"\n{body}\n')
        (self.bin / name).chmod(0o755)

    def run(self, *args):
        self.log.unlink(missing_ok=True)
        env = dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin", RAYE_ROOT=str(self.root))
        code = subprocess.run(["sh", str(SCRIPT), *args], env=env, capture_output=True).returncode
        return code, [line.split()[0] for line in self.log.read_text().splitlines()] if self.log.exists() else []


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_another_grub_renews_the_loader_then_the_menu(world):
    assert world.run() == (0, ["grub-install", "update-grub"])
    asked = world.log.read_text()
    assert "--no-nvram" in asked and "--bootloader-id=Raye" in asked
    # only what this GRUB has: a name it doesn't know is an error
    assert "--modules=ext2 normal --install-modules=ext2 normal\n" in asked
    assert world.read(OWN) == world.read(FALLBACK) == "new loader"
    assert not (world.root / "boot/efi/raye-new").exists()


def test_the_old_loader_is_whole_until_the_new_one_is(world):
    world.run()
    assert world.read("meanwhile") == "old loader"


def test_modules_that_are_not_inside_are_there_too(world):
    world.run()
    assert world.read("boot/grub/x86_64-efi/hexdump.mod") == "new"


def test_modules_that_cannot_be_copied_are_tried_again(world):
    world.program("grub-install", INSTALL + 'rm -r "$RAYE_ROOT/boot/grub/x86_64-efi"')
    # the menu and the loader don't need them
    assert world.run() == (0, ["grub-install", "update-grub"])
    assert world.read(OWN) == "new loader"
    world.program("grub-install", INSTALL)
    assert world.run() == (0, ["grub-install", "update-grub"])
    assert world.run() == (0, ["update-grub"])


def test_the_same_grub_only_writes_the_menu(world):
    world.run()
    assert world.run() == (0, ["update-grub"])
    world.write("usr/lib/grub/x86_64-efi/normal.mod", "newer")
    assert world.run() == (0, ["grub-install", "update-grub"])


def test_a_loader_with_other_modules_inside_is_renewed(world):
    world.run()
    world.write("usr/lib/grub/x86_64-efi/btrfs.mod", "new")
    assert world.run() == (0, ["grub-install", "update-grub"])


def test_the_fallback_of_another_system_stays(world):
    world.write(FALLBACK, "Windows")
    assert world.run()[0] == 0
    assert world.read(FALLBACK) == "Windows"


def test_without_a_fallback_ours_goes_there(world):
    (world.root / FALLBACK).unlink()
    (world.root / FALLBACK).parent.rmdir()
    assert world.run() == (0, ["grub-install", "update-grub"])
    assert world.read(FALLBACK) == "new loader"
    # also on a system that was installed before this
    (world.root / FALLBACK).unlink()
    assert world.run() == (0, ["update-grub"])
    assert world.read(FALLBACK) == "new loader"


@pytest.mark.parametrize("body", ["exit 1", INSTALL + "exit 1", "exit 0"])
def test_a_loader_that_cannot_be_renewed_keeps_its_menu(world, body):
    world.program("grub-install", body)
    assert world.run() == (1, ["grub-install"])
    assert world.read(OWN) == world.read(FALLBACK) == "old loader"
    assert not (world.root / "boot/efi/raye-new").exists()
    # and the next time tries again
    world.program("grub-install", INSTALL)
    assert world.run() == (0, ["grub-install", "update-grub"])


def test_a_pc_without_efi_only_writes_the_menu(world):
    (world.root / OWN).unlink()
    assert world.run() == (0, ["update-grub"])


def test_nothing_happens_without_a_menu(world):
    (world.root / "boot/grub/grub.cfg").unlink()
    assert world.run() == (0, [])


def test_raye_setup_writes_the_first_menu(world):
    (world.root / "boot/grub/grub.cfg").unlink()
    assert world.run("-o", "/boot/grub/grub.cfg") == (0, ["grub-install", "update-grub"])
    assert "update-grub -o /boot/grub/grub.cfg\n" in world.log.read_text()
