# SPDX-License-Identifier: GPL-3.0-or-later
"""raye-drivers: NVIDIA's driver comes in by itself, once, and again when the
cards change; other PCs are left alone. pacman and getent are stand-ins."""
import os
import subprocess
import time
from pathlib import Path

import pytest

PROGRAM = Path(__file__).with_name("raye-drivers")
RTX, OLD, AMD = ("0x10de", "0x2c05"), ("0x10de", "0x1c03"), ("0x1002", "0x73bf")

PACMAN = """#!/bin/sh
echo "$*" >> "$T/log"
case $1 in
    -T) [ -e "$T/installed" ] ;;
    -Sy) [ ! -e "$T/unread" ] ;;
    -Si) [ -e "$T/offered" ] ;;
    -S|-U) [ ! -e "$T/fails" ] && touch "$T/installed" ;;
    -Qpq) f=${2##*/}; echo "${f%%-1-*}" ;;
esac
"""


class PC:
    def __init__(self, tmp, *cards):
        self.tmp, self.state = tmp, tmp / "state"
        (tmp / "bin").mkdir()
        self.stub("pacman", PACMAN)
        self.stub("getent", '#!/bin/sh\n[ ! -e "$T/offline" ]\n')
        self.set("offered")
        self.cards(*cards)

    def stub(self, name, text):
        (self.tmp / "bin" / name).write_text(text)
        (self.tmp / "bin" / name).chmod(0o755)

    def set(self, name):
        (self.tmp / name).touch()

    def unset(self, name):
        (self.tmp / name).unlink()

    def cards(self, *cards):
        subprocess.run(["rm", "-rf", str(self.tmp / "sys")], check=True)
        for i, (vendor, device) in enumerate(cards):
            d = self.tmp / f"sys/bus/pci/devices/0000:0{i}:00.0"
            d.mkdir(parents=True)
            (d / "class").write_text("0x030000\n")
            (d / "vendor").write_text(vendor + "\n")
            (d / "device").write_text(device + "\n")
        net = self.tmp / "sys/bus/pci/devices/0000:09:00.0"
        net.mkdir(parents=True)
        for name, text in (("class", "0x020000"), ("vendor", "0x10de"), ("device", "0x2c05")):
            (net / name).write_text(text + "\n")

    def run(self, *args):
        (self.tmp / "log").write_text("")
        env = {"PATH": f"{self.tmp}/bin:/usr/bin:/bin", "T": str(self.tmp),
               "RAYE_DRIVERS_STATE": str(self.state), "RAYE_SYS": str(self.tmp / "sys"),
               "RAYE_PACMAN_LOCK": str(self.tmp / "db.lck"), "RAYE_PATIENCE": "1"}
        return subprocess.run(["sh", str(PROGRAM), *args], env=env, capture_output=True, text=True).returncode

    @property
    def log(self):
        return (self.tmp / "log").read_text()

    @property
    def said(self):
        f = self.state / "drivers-done"
        return f.read_text().strip() if f.exists() else None

    @property
    def problem(self):
        """What raye-hw-notice tells the person."""
        f = self.state / "drivers-problem"
        if not f.exists():
            return None
        reason, boot = f.read_text().split()
        assert boot == Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return reason


def test_the_driver_comes_in_once(tmp_path):
    pc = PC(tmp_path, RTX)
    assert pc.run("--needed") == 0
    assert pc.run() == 0
    assert "-S --noconfirm --needed raye-nvidia" in pc.log
    assert pc.said == "installed raye-nvidia" and pc.problem == "restart"
    assert pc.run("--needed") == 1
    assert pc.run() == 0 and pc.log == ""


@pytest.mark.parametrize("cards", [(AMD,), (OLD,), (), (OLD, AMD)])
def test_other_pcs_are_left_alone(tmp_path, cards):
    pc = PC(tmp_path, *cards)
    assert pc.run() == 0
    assert "-S" not in pc.log.replace("-Si", "")
    assert pc.said == "nothing to install"
    assert pc.problem == ("old" if OLD in cards else None)
    assert pc.run("--needed") == 1


def test_a_card_given_to_a_virtual_machine_needs_none(tmp_path):
    pc = PC(tmp_path, RTX, AMD)
    (tmp_path / "sys/bus/pci/drivers/vfio-pci").mkdir(parents=True)
    (tmp_path / "sys/bus/pci/devices/0000:00:00.0/driver").symlink_to("../../drivers/vfio-pci")
    assert pc.run() == 0 and pc.said == "nothing to install" and pc.problem is None


@pytest.mark.parametrize("cards", [(AMD, RTX), (OLD, RTX), (RTX, RTX), (("0x10de", "0x1e02"),)])
def test_one_card_that_needs_it_is_enough(tmp_path, cards):
    pc = PC(tmp_path, *cards)
    assert pc.run() == 0 and pc.said == "installed raye-nvidia"


def test_no_network_is_for_later(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.set("offline")
    assert pc.run() == 75 and pc.said is None and pc.problem == "offline"
    assert pc.run("--needed") == 0
    pc.unset("offline")
    assert pc.run() == 0 and pc.said == "installed raye-nvidia"


def test_a_repository_without_it_is_for_later(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.unset("offered")
    assert pc.run() == 0 and pc.said is None and pc.problem == "missing"
    assert pc.run("--needed") == 0


def test_a_failed_install_is_not_done(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.set("fails")
    assert pc.run() == 1 and pc.said is None and pc.problem == "failed"
    pc.unset("fails")
    assert pc.run() == 0 and pc.problem == "restart"


def test_lists_that_cannot_be_read_are_a_failure(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.set("unread")
    assert pc.run() == 1 and pc.said is None and pc.problem == "failed"


def test_it_waits_for_pacman(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.set("db.lck")
    before = time.monotonic()
    assert pc.run() == 0 and time.monotonic() - before >= 1


def test_a_driver_that_is_there_stays(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.set("installed")
    assert pc.run() == 0
    assert pc.said == "kept the installed NVIDIA driver" and "-S" not in pc.log and pc.problem is None


def test_a_new_card_is_looked_at(tmp_path):
    pc = PC(tmp_path, AMD)
    assert pc.run() == 0 and pc.run("--needed") == 1
    pc.cards(RTX)
    assert pc.run("--needed") == 0
    assert pc.run() == 0 and pc.said == "installed raye-nvidia"


def test_asked_again(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.state.mkdir()
    (pc.state / "drivers-done").write_text("nothing to install\n")
    assert pc.run("--needed") == 1             # keeps the cards from here on
    assert pc.run() == 0 and pc.said == "nothing to install"
    assert pc.run("--again") == 0 and pc.said == "installed raye-nvidia"


def test_setup_brings_the_files(tmp_path):
    pc = PC(tmp_path, RTX)
    pc.set("offline")
    folder = tmp_path / "with space"
    folder.mkdir()
    for name in ("nvidia-utils-1-1-x86_64", "raye-nvidia-1-1-any"):
        (folder / f"{name}.pkg.tar.zst").touch()
    assert pc.run("--files", str(folder)) == 0
    assert f"-U --noconfirm --needed {folder}/nvidia-utils-1-1-x86_64.pkg.tar.zst" in pc.log
    assert "--asdeps nvidia-utils" in pc.log and "--asdeps raye-nvidia" not in pc.log
    assert pc.said == "installed raye-nvidia" and pc.run("--needed") == 1 and pc.problem is None


def test_setup_without_files_or_card(tmp_path):
    pc = PC(tmp_path, RTX)
    (tmp_path / "empty").mkdir()
    assert pc.run("--files", str(tmp_path / "empty")) == 1 and pc.said is None
    pc.cards(AMD)
    assert pc.run("--files", str(tmp_path / "empty")) == 0 and pc.said == "nothing to install"
