# SPDX-License-Identifier: GPL-3.0-or-later
"""raye-target: what turns the copy of the live system into an installed one.

The real script runs on folders made here. chroot is replaced by a program
that only writes down what it was asked, so nothing of this machine changes.
"""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).parent.parent / "usr/libexec/raye-target"
PRESET = pathlib.Path("/usr/share/mkinitcpio/hook.preset")
# what Calamares' grubcfg job leaves
GRUB = "GRUB_DEFAULT='0'\nGRUB_DISTRIBUTOR=\"Arch\"\nGRUB_CMDLINE_LINUX_DEFAULT='quiet loglevel=3'\n"
IMAGE = "archisobasedir=raye archisosearchuuid=2026-12-22-20-15-00-00 quiet"


def write(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class World:
    def __init__(self, tmp_path):
        self.live, self.root = tmp_path / "live", tmp_path / "target"
        self.calls, self.stub = tmp_path / "calls", tmp_path / "stub"
        self.cmdline = tmp_path / "cmdline"
        self.cmdline.write_text(IMAGE + "\n")
        self.calls.write_text("")
        write(self.stub / "chroot", f'#!/bin/sh\nshift\necho "$*" >> {self.calls}\n'
                                    'case "$*" in "pacman -Qq "*) [ -e "$STUB_HAS/$3" ] ;; esac\n')
        (self.stub / "chroot").chmod(0o755)
        write(self.stub / "findmnt", f'#!/bin/sh\ncat {tmp_path}/filesystem\n')
        write(tmp_path / "filesystem", "ext4\n")
        self.filesystem = tmp_path / "filesystem"
        write(self.stub / "grub-editenv", '#!/bin/sh\n[ "$2" = create ] && exec touch "$1"\n'
                                          'f=$1; shift 2; printf "%s\\n" "$@" >> "$f"\n')
        for name in ("findmnt", "grub-editenv"):
            (self.stub / name).chmod(0o755)
        self.has = tmp_path / "has"
        self.has.mkdir()
        for name, text in {
            "etc/passwd": "root:x:0:0::/root:/bin/bash\n",
            "etc/sudoers.d/raye-live": "raye ALL=(ALL) NOPASSWD: ALL\n",
            "etc/sddm.conf.d/raye-live.conf": "[Autologin]\nUser=raye\n",
            "etc/mkinitcpio.conf.d/raye-live.conf": "HOOKS=(base udev archiso)\n",
            "etc/mkinitcpio.d/linux-raye.preset": "PRESETS=('live')\n",
            "etc/systemd/system/raye-live-user.service": "[Unit]\n",
            "etc/locale.gen": "en_US.UTF-8 UTF-8\n",
            "etc/vconsole.conf": "KEYMAP=us\n",
            "etc/default/grub": GRUB,
            "etc/pacman.d/mirrorlist": "## Worldwide\n#Server = https://example.org/$repo/os/$arch\n",
            "usr/lib/raye-live/make-live-user": "#!/bin/sh\n",
            "usr/lib/modules/7.1-raye/vmlinuz": "KERNEL",
            "usr/lib/modules/7.1-raye/pkgbase": "linux-raye\n",
            "usr/share/mkinitcpio/hook.preset": PRESET.read_text(),
            "usr/share/i18n/SUPPORTED": "en_US.UTF-8 UTF-8\nen_US ISO-8859-1\nfr_FR.UTF-8 UTF-8\n",
            "usr/share/kbd/keymaps/i386/qwerty/us.map.gz": "",
        }.items():
            write(self.live / name, text)
        wants = self.live / "etc/systemd/system/multi-user.target.wants"
        wants.mkdir()
        (wants / "raye-live-user.service").symlink_to("/etc/systemd/system/raye-live-user.service")
        (wants / "NetworkManager.service").symlink_to("/usr/lib/systemd/system/NetworkManager.service")
        shutil.copytree(self.live, self.root, symlinks=True)

    def run(self, step, root=None):
        env = {"PATH": f"{self.stub}:/usr/bin:/bin", "STUB_HAS": str(self.has),
               "RAYE_LIVE_ROOT": str(self.live), "RAYE_CMDLINE": str(self.cmdline)}
        return subprocess.run(["bash", str(SCRIPT), step, str(root or self.root)],
                              env=env, capture_output=True, text=True)

    def asked(self):
        return self.calls.read_text().splitlines()

    def read(self, name):
        return (self.root / name).read_text()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_nothing_of_the_live_session_is_left(world):
    done = world.run("prepare")
    assert done.returncode == 0, done.stderr
    left = [str(p.relative_to(world.root)) for p in world.root.rglob("*") if "raye-live" in str(p)]
    assert left == []
    wants = world.root / "etc/systemd/system/multi-user.target.wants"
    assert [p.name for p in wants.iterdir()] == ["NetworkManager.service"], "the services stay"


def test_the_kernel_and_its_own_preset_are_put_in_place(world):
    assert world.run("prepare").returncode == 0
    assert world.read("boot/vmlinuz-linux-raye") == "KERNEL"
    preset = world.read("etc/mkinitcpio.d/linux-raye.preset")
    assert preset == PRESET.read_text().replace("%PKGBASE%", "linux-raye")
    assert "live" not in preset


def test_a_copy_without_a_kernel_stops_the_install(world):
    for folder in (world.live, world.root):
        shutil.rmtree(folder / "usr/lib/modules/7.1-raye")
    done = world.run("prepare")
    assert done.returncode != 0 and "no kernel" in done.stderr


@pytest.mark.parametrize("damage", [
    lambda root: (root / "usr/share/i18n/SUPPORTED").unlink(),
    lambda root: (root / "usr/share/i18n/SUPPORTED").write_text("cut short"),
    lambda root: shutil.rmtree(root / "usr/share"),
])
def test_a_copy_that_misses_something_stops_the_install(world, damage):
    damage(world.root)
    done = world.run("prepare")
    assert done.returncode != 0
    assert "could be read from" in done.stderr
    assert (world.root / "etc/sudoers.d/raye-live").exists(), "stopped before changing anything"


def test_the_message_is_one_the_last_page_knows_as_a_bad_stick():
    strings = (SCRIPT.parents[2] / "etc/calamares/branding/raye/strings.js").read_text()
    words = re.findall(r'"([^"]+)"', re.search(r"var mediumErrors = \[(.*?)\]", strings).group(1))
    default = re.search(r"RAYE_LIVE_ROOT:-([^}]+)", SCRIPT.read_text()).group(1)
    assert any(word in default for word in words)


def test_an_account_the_image_would_carry_is_removed(world):
    for folder in (world.live, world.root):
        write(folder / "etc/passwd", "root:x:0:0::/root:/bin/bash\nraye:x:1000:1000::/home/raye:/bin/bash\n")
    assert world.run("prepare").returncode == 0
    assert "userdel --remove raye" in world.asked()


def test_no_account_is_touched_when_there_is_none(world):
    assert world.run("prepare").returncode == 0
    assert not [c for c in world.asked() if c.startswith("userdel")]


def test_every_language_can_be_chosen_and_none_is_on(world):
    assert world.run("prepare").returncode == 0
    lines = world.read("etc/locale.gen").splitlines()
    assert "#fr_FR.UTF-8 UTF-8" in lines and "#en_US.UTF-8 UTF-8" in lines
    assert all(line.startswith("#") for line in lines)


def test_pacman_gets_a_server_and_keys_of_its_own(world):
    assert world.run("prepare").returncode == 0
    servers = [l for l in world.read("etc/pacman.d/mirrorlist").splitlines() if l.startswith("Server")]
    assert servers == ["Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch"]
    asked = world.asked()
    assert asked.index("pacman-key --init") < asked.index("pacman-key --populate archlinux")
    assert "gpgconf --homedir /etc/pacman.d/gnupg --kill all" in asked, "it would keep the disk busy"


def test_a_server_someone_chose_stays_the_only_one(world):
    for folder in (world.live, world.root):
        write(folder / "etc/pacman.d/mirrorlist", "Server = https://mirror.example.org/$repo/os/$arch\n")
    assert world.run("prepare").returncode == 0
    assert "geo.mirror" not in world.read("etc/pacman.d/mirrorlist")


def hooks(world, given):
    file = world.root / "etc/mkinitcpio.conf.d/raye-plymouth.conf"
    # the file asks for Plymouth on the system it is on: here, the folder
    text = file.read_text().replace("/usr/lib/initcpio", f"{world.root}/usr/lib/initcpio")
    done = subprocess.run(["bash", "-uc", f'HOOKS=({given})\n{text}\necho "${{HOOKS[@]}}"'],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_the_start_screen_goes_right_after_systemd(world):
    for folder in (world.live, world.root):
        write(folder / "usr/lib/initcpio/install/plymouth")
    assert world.run("prepare").returncode == 0
    assert hooks(world, "base systemd autodetect block") == "base systemd plymouth autodetect block"
    assert hooks(world, "base udev block") == "base udev plymouth block"
    assert hooks(world, "base systemd plymouth block") == "base systemd plymouth block"
    (world.root / "usr/lib/initcpio/install/plymouth").unlink()
    assert hooks(world, "base systemd block") == "base systemd block", "Plymouth was removed later"


def test_no_start_screen_without_plymouth(world):
    assert world.run("prepare").returncode == 0
    assert not (world.root / "etc/mkinitcpio.conf.d/raye-plymouth.conf").exists()


def test_the_name_in_the_boot_menu(world):
    assert world.run("finish").returncode == 0
    text = world.read("etc/default/grub")
    assert 'GRUB_DISTRIBUTOR="Raye Arch"\n' in text and '"Arch"' not in text
    assert "GRUB_CMDLINE_LINUX_DEFAULT='quiet loglevel=3'\n" in text, "nothing of the stick's own line"


@pytest.mark.parametrize("before,after", [
    ("'quiet loglevel=3'", "'quiet loglevel=3 nomodeset'"),
    ('"quiet"', '"quiet nomodeset"'),
    ("''", "' nomodeset'"),
    ("'nomodeset quiet'", "'nomodeset quiet'"),
])
def test_safe_graphics_are_kept(world, before, after):
    world.cmdline.write_text("archisobasedir=raye nomodeset\n")
    write(world.root / "etc/default/grub", f"GRUB_CMDLINE_LINUX_DEFAULT={before}\n")
    assert world.run("finish").returncode == 0
    assert f"GRUB_CMDLINE_LINUX_DEFAULT={after}\n" in world.read("etc/default/grub")


def test_safe_graphics_become_the_first_step_down(world):
    world.cmdline.write_text("archisobasedir=raye nomodeset\n")
    write(world.root / "etc/grub.d/09_raye_graphics")
    assert world.run("finish").returncode == 0
    assert world.read("boot/grub/grubenv").splitlines() == ["raye_gfx_level=1", "raye_gfx_fails=0"]
    assert "nomodeset" not in world.read("etc/default/grub")


def test_safe_graphics_stay_where_the_menu_cannot_step_down(world):
    world.cmdline.write_text("archisobasedir=raye nomodeset\n")
    world.filesystem.write_text("btrfs\n")
    write(world.root / "etc/grub.d/09_raye_graphics")
    assert world.run("finish").returncode == 0
    assert world.read("boot/grub/grubenv") == ""
    assert "nomodeset" in world.read("etc/default/grub")


def test_an_older_amd_card_is_noted_for_the_menu(world):
    write(world.root / "usr/lib/raye/raye-amd-dce", '#!/bin/sh\necho "dce $1" >> "$RAYE_GRUBENV"\n')
    (world.root / "usr/lib/raye/raye-amd-dce").chmod(0o755)
    assert world.run("finish").returncode == 0
    assert world.read("boot/grub/grubenv") == "dce --sync\n"
    assert "nomodeset" not in world.read("etc/default/grub")


def test_the_start_screen_is_asked_for_when_it_is_there(world):
    write(world.root / "usr/bin/plymouth")
    (world.root / "usr/bin/plymouth").chmod(0o755)
    for _ in range(2):
        assert world.run("finish").returncode == 0
        assert "GRUB_CMDLINE_LINUX_DEFAULT='quiet loglevel=3 splash'\n" in world.read("etc/default/grub")


def test_the_clock_is_kept_right(world):
    assert world.run("prepare").returncode == 0
    assert "systemctl enable systemd-timesyncd.service" in world.asked()


def test_the_services_of_raye_base_are_turned_on(world):
    units = "usr/lib/systemd/system"
    for name in ("NetworkManager", "bluetooth", "systemd-networkd"):
        write(world.root / units / f"{name}.service")
    write(world.root / "usr/lib/systemd/system-preset/50-raye.preset",
          "# a remark\n\nenable NetworkManager.service\nenable smartd.service\n"
          "enable bluetooth.service\ndisable systemd-networkd*\n")
    assert world.run("prepare").returncode == 0
    assert [line for line in world.asked() if line.startswith("systemctl")] == [
        "systemctl enable NetworkManager.service", "systemctl enable bluetooth.service"]


def test_the_installer_leaves_and_the_boot_loader_stays(world):
    for name in ("raye-installer", "calamares", "mkinitcpio-archiso", "grub", "efibootmgr"):
        write(world.has / name)
    assert world.run("finish").returncode == 0
    asked = world.asked()
    assert "pacman -R --noconfirm raye-installer calamares mkinitcpio-archiso" in asked
    assert "pacman -D --asexplicit grub" in asked
    assert "pacman -D --asexplicit os-prober" not in asked, "it is not installed"


def test_the_drivers_come_from_the_stick(world):
    files = world.root / "usr/share/raye/stick"
    write(files / "graphics/raye-nvidia-1-1-any.pkg.tar.zst")
    write(files / "wifi/linux-raye-broadcom-wl-1-1-x86_64.pkg.tar.zst")
    assert world.run("finish").returncode == 0
    calls = world.calls.read_text().splitlines()
    assert "/usr/lib/raye/raye-drivers --files /usr/share/raye/stick/graphics" in calls
    assert "/usr/lib/raye/raye-hw-drivers --files /usr/share/raye/stick/wifi" in calls
    assert not files.exists()


def test_a_stick_without_drivers(world):
    assert world.run("finish").returncode == 0
    assert "drivers" not in world.calls.read_text()


def test_the_marks_of_the_image_are_gone(world):
    write(world.root / "etc/os-release", 'NAME="Raye Arch"\nIMAGE_ID=raye-arch\nIMAGE_VERSION=2026.12.26\n')
    assert world.run("finish").returncode == 0
    assert world.read("etc/os-release") == 'NAME="Raye Arch"\n'


@pytest.mark.parametrize("name,want", [("us", "us"), ("nowhere", "us"), ("", "")])
def test_a_console_keymap_that_does_not_exist_becomes_us(world, name, want):
    write(world.root / "etc/vconsole.conf", f"KEYMAP={name}\nFONT=x\n")
    assert world.run("finish").returncode == 0
    assert world.read("etc/vconsole.conf") == f"KEYMAP={want}\nFONT=x\n"


@pytest.mark.parametrize("step", ["prepare", "finish"])
@pytest.mark.parametrize("root", ["/", "/../", "/nowhere-at-all", "/usr/.."])
def test_the_running_system_is_never_the_target(world, step, root):
    done = world.run(step, root)
    assert done.returncode != 0
    assert world.asked() == []


def test_a_folder_that_holds_no_system_is_refused(world, tmp_path):
    (tmp_path / "empty").mkdir()
    done = world.run("prepare", tmp_path / "empty")
    assert done.returncode != 0 and "does not hold a system" in done.stderr


def test_an_unknown_step_does_nothing(world):
    assert world.run("everything").returncode != 0
    assert world.asked() == []


def test_it_is_a_program_that_parses():
    assert os.access(SCRIPT, os.X_OK)
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)
