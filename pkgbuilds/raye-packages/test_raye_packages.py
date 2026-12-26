# SPDX-License-Identifier: GPL-3.0-or-later
"""raye_packages.py against a small package database made here."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "raye_packages.py")
OURS = "Raye Arch <https://github.com/Raye-Linux/raye-arch>"
ARCH = "Some One <one@archlinux.org>"


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "root"
    (root / "usr/bin").mkdir(parents=True)
    (root / "bin").symlink_to("usr/bin")
    for name in ("dpkg-query", "apt-cache", "apt-get", "ubuntu-drivers"):
        (tmp_path / f"raye-{name}").symlink_to(SCRIPT)

    class World:
        def says(self, command, text):
            (root / "says").mkdir(exist_ok=True)
            (root / "says" / command).write_text(text)

        def add(self, name, version="1.0-1", depends=(), provides=(), files=(), size=2048,
                packager=ARCH, validation="pgp", backup=()):
            d = root / f"var/lib/pacman/local/{name}-{version}"
            d.mkdir(parents=True)
            parts = {"NAME": [name], "VERSION": [version], "ARCH": ["x86_64"], "PACKAGER": [packager],
                     "SIZE": [str(size)], "VALIDATION": [validation], "DEPENDS": list(depends),
                     "PROVIDES": list(provides)}
            (d / "desc").write_text("".join(f"%{k}%\n" + "\n".join(v) + "\n\n" for k, v in parts.items() if v))
            (d / "files").write_text("%FILES%\n" + "\n".join(files) + "\n"
                                     + ("\n%BACKUP%\n" + "\n".join(f"{b}\tabc" for b in backup) + "\n" if backup else ""))

        def ask(self, tool, *args):
            path = SCRIPT if tool == "raye-packages" else str(tmp_path / f"raye-{tool}")
            # not isolated here, so that the test's root is seen
            return subprocess.run([sys.executable, path, *args], capture_output=True, text=True,
                                  env={"RAYE_PACKAGES_ROOT": str(root), "PATH": "/usr/bin"})
    w = World()
    w.add("glibc", "2.42-3", files=["usr/", "usr/lib/", "usr/lib/libc.so.6"], size=50_000_000)
    w.add("qt6-base", "6.9.1-2", depends=["glibc"], provides=["libQt6Core.so=6-64"])
    w.add("jack2", "1.9-1", depends=["glibc"], provides=["jack", "libjack.so=0-64"])
    w.add("pipewire-jack", "1:1.4-1", depends=["glibc"], provides=["jack", "libjack.so=0-64"])
    w.add("synth", depends=["jack>=1", "libjack.so=0-64"])
    w.add("viewer", "5:2.0-1", depends=["qt6-base>=6.8", "libQt6Core.so=6-64"], size=1025,
          files=["usr/bin/viewer", "usr/share/applications/viewer.desktop"])
    w.add("raye-desktop", depends=["viewer"], packager=OURS, validation="sha256")
    return w


def test_whose_file_it_is(world):
    r = world.ask("dpkg-query", "-S", "/usr/bin/viewer", "/nowhere", "/bin/viewer")
    assert r.stdout == "viewer: /usr/bin/viewer\nviewer: /bin/viewer\n"
    assert r.stderr == "dpkg-query: no path found matching pattern /nowhere\n"
    assert r.returncode == 1


def test_a_line_for_each_package_that_is_asked_for(world):
    r = world.ask("dpkg-query", "-W", "-f=${binary:Package}\\t${Version}\\t${Installed-Size}\\n", "viewer", "glibc")
    assert r.stdout == "viewer\t5:2.0-1\t2\nglibc\t2.42-3\t48829\n"
    assert r.returncode == 0


def test_a_package_that_is_not_here(world):
    r = world.ask("dpkg-query", "-W", "-f=${db:Status-Abbrev}", "nothing")
    assert (r.returncode, r.stdout) == (1, "")
    assert "no packages found" in r.stderr
    assert world.ask("dpkg-query", "-W", "-f=${db:Status-Abbrev}", "viewer").stdout == "ii "


def test_names_can_be_a_pattern(world):
    r = world.ask("dpkg-query", "-W", "-f", "${Status} ${Package}\\n", "*jack*", "jack2", "qt6-base")
    assert r.stdout.splitlines() == [f"install ok installed {n}" for n in ("jack2", "pipewire-jack", "qt6-base")]
    assert r.returncode == 0
    r = world.ask("dpkg-query", "-W", "-f=${db:Status-Abbrev} ${Package}\\n", "nvidia-driver-*", "glibc")
    assert (r.stdout, r.returncode) == ("ii  glibc\n", 1)
    assert "no packages found matching nvidia-driver-*" in r.stderr


def test_nothing_says_that_a_package_is_essential(world):
    r = world.ask("dpkg-query", "-W", "-f=${db:Status-Status}\t${Essential}\t${Priority}", "glibc")
    assert r.stdout == "installed\t\t"


def test_all_packages_with_what_they_need(world):
    r = world.ask("dpkg-query", "-W", "-f", "${Package}\\t${db:Status-Abbrev}\\t${Pre-Depends}\\t${Depends}\\t"
                  "${Recommends}\\t${Provides}\\n")
    lines = {line.split("\t")[0]: line for line in r.stdout.splitlines()}
    assert len(lines) == 7
    assert lines["viewer"] == "viewer\tii \t\tqt6-base (>= 6.8), libQt6Core.so (= 6-64)\t\t"
    assert lines["qt6-base"].endswith("\tglibc\t\tlibQt6Core.so (= 6-64)")


def test_the_files_of_a_package(world):
    assert world.ask("dpkg-query", "-L", "glibc").stdout == "/usr\n/usr/lib\n/usr/lib/libc.so.6\n"


def test_all_that_is_needed(world):
    r = world.ask("apt-cache", "depends", "--recurse", "--no-recommends", "raye-desktop", "raye-system")
    names = [line for line in r.stdout.splitlines() if not line.startswith(" ")]
    assert names == ["raye-desktop", "viewer", "qt6-base", "glibc"]
    assert "  Depends: qt6-base" in r.stdout


def leaving(world, name):
    r = world.ask("apt-get", "--simulate", "remove", name)
    assert r.returncode == 0
    return [line.split()[1] for line in r.stdout.splitlines() if line.startswith("Remv ")]


def test_what_leaves_with_a_package(world):
    assert leaving(world, "raye-desktop") == ["raye-desktop"]
    assert leaving(world, "qt6-base") == ["qt6-base", "viewer", "raye-desktop"]


def test_a_package_that_another_can_stand_in_for(world):
    # jack has no version here, so ">= 1" is only met by one that has it
    assert leaving(world, "jack2") == ["jack2"]
    # another version of the same library is no stand-in
    world.add("jack3", provides=["libjack.so=1-64"])
    world.add("tuner", depends=["libjack.so=1-64"])
    assert leaving(world, "jack2") == ["jack2"]
    assert leaving(world, "jack3") == ["jack3", "tuner"]


def test_it_never_removes_anything(world):
    assert world.ask("apt-get", "remove", "viewer").returncode == 100
    assert world.ask("apt-get", "--simulate", "install", "viewer").returncode == 100
    assert world.ask("apt-get", "--simulate", "remove", "nothing").returncode == 100


@pytest.mark.parametrize("packager,validation,want", [
    (OURS, "sha256", "Raye Arch"),
    (ARCH, "pgp", "Raye Arch"),
    (ARCH, "none", ""),  # anyone can write that name into a package
    ("Unknown Packager", "none", ""),
    ("Fake one@archlinux.org> <x@example.org>", "pgp", ""),
])
def test_who_made_it(world, packager, validation, want):
    world.add("tool", packager=packager, validation=validation, files=["usr/bin/tool"])
    r = world.ask("raye-packages", "publisher", "/usr/bin/tool")
    assert r.stdout.strip() == want
    assert r.returncode == (0 if want else 1)


def test_a_file_of_no_package_has_no_maker(world):
    assert world.ask("raye-packages", "publisher", "/tmp/setup").returncode == 1


def test_there_are_no_driver_packages_of_ubuntu(world):
    r = world.ask("apt-cache", "pkgnames", "linux-modules-nvidia-")
    assert (r.stdout, r.stderr, r.returncode) == ("", "", 0)


def card(slot, maker, model, kind="VGA compatible controller [0300]"):
    return f"Slot:\t{slot}\nClass:\t{kind}\nVendor:\t{maker}\nDevice:\t{model}\nRev:\ta1\n\n"


NVIDIA = "NVIDIA Corporation [10de]"
RTX = card("0000:01:00.0", NVIDIA, "GB203 [GeForce RTX 5070 Ti] [2c05]")
OFFER = """== 0000:01:00.0 ==
vendor   : NVIDIA Corporation
model    : GB203 [GeForce RTX 5070 Ti]
driver   : raye-nvidia - distro non-free recommended
driver   : nouveau - distro free builtin
"""


def test_the_driver_of_an_nvidia_card(world):
    sound = card("0000:01:00.1", NVIDIA, "GB203 Audio [22e9]", "Audio device [0403]")
    amd = card("0000:03:00.0", "AMD/ATI [1002]", "Navi 21 [73bf]")
    world.says("lspci -Dvmmnn", amd + RTX + sound + RTX.replace("01:00", "07:00"))
    assert world.ask("ubuntu-drivers", "devices").stdout == ""      # nowhere to get it from
    world.says("pacman -Si", "Name : raye-nvidia\n")
    r = world.ask("ubuntu-drivers", "devices")
    assert (r.stdout, r.returncode) == (OFFER, 0)
    assert world.ask("ubuntu-drivers", "list").stdout == ""


def test_an_installed_driver_is_shown_without_a_repository(world):
    world.says("lspci -Dvmmnn", RTX)
    world.add("raye-nvidia", packager=OURS)
    assert world.ask("ubuntu-drivers", "devices").stdout == OFFER


def test_an_older_card_has_no_other_driver(world):
    world.says("lspci -Dvmmnn", card("0000:01:00.0", NVIDIA, "GP106 [GeForce GTX 1060 6GB] [1c03]"))
    world.says("pacman -Si", "Name : raye-nvidia\n")
    r = world.ask("ubuntu-drivers", "devices")
    assert (r.stdout, r.returncode, r.stderr) == ("", 0, "")
