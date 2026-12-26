# SPDX-License-Identifier: GPL-3.0-or-later
"""raye-boot-menu: the loader is renewed before the menu, and only when it is
Raye's and older than the GRUB that is installed."""
import os
import pathlib
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).with_name("raye-boot-menu")


class World:
    def __init__(self, tmp_path):
        self.root = tmp_path / "root"
        self.bin = tmp_path / "bin"
        self.log = tmp_path / "log"
        self.write("boot/grub/grub.cfg", "old menu")
        self.write("usr/lib/grub/x86_64-efi/normal.mod", "new")
        self.write("boot/grub/x86_64-efi/normal.mod", "old")
        self.write("boot/efi/EFI/Raye/grubx64.efi", "old loader")
        self.write("boot/efi/EFI/BOOT/BOOTX64.EFI", "old loader")
        self.program("grub-install", f'printf "new loader" > "{self.root}/boot/efi/EFI/Raye/grubx64.efi"')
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

    def run(self):
        env = dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin", RAYE_ROOT=str(self.root))
        code = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True).returncode
        return code, [line.split()[0] for line in self.log.read_text().splitlines()] if self.log.exists() else []


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_a_newer_grub_renews_the_loader_then_the_menu(world):
    assert world.run() == (0, ["grub-install", "update-grub"])
    assert "--no-nvram" in world.log.read_text() and "--bootloader-id=Raye" in world.log.read_text()
    assert world.read("boot/efi/EFI/BOOT/BOOTX64.EFI") == "new loader"


def test_the_same_grub_only_writes_the_menu(world):
    world.write("boot/grub/x86_64-efi/normal.mod", "new")
    assert world.run() == (0, ["update-grub"])


def test_the_fallback_of_another_system_stays(world):
    world.write("boot/efi/EFI/BOOT/BOOTX64.EFI", "Windows")
    assert world.run()[0] == 0
    assert world.read("boot/efi/EFI/BOOT/BOOTX64.EFI") == "Windows"


def test_a_loader_that_cannot_be_renewed_keeps_its_menu(world):
    world.program("grub-install", "exit 1")
    assert world.run() == (1, ["grub-install"])
    assert world.read("boot/efi/EFI/BOOT/BOOTX64.EFI") == "old loader"


def test_a_pc_without_efi_only_writes_the_menu(world):
    (world.root / "boot/efi/EFI/Raye/grubx64.efi").unlink()
    assert world.run() == (0, ["update-grub"])


def test_nothing_happens_without_a_menu(world):
    (world.root / "boot/grub/grub.cfg").unlink()
    assert world.run() == (0, [])
