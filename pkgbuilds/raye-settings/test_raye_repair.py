# SPDX-License-Identifier: GPL-3.0-or-later
"""raye-repair.py on a small system made here, with a stand-in for pacman."""
import gzip
import hashlib
import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("repair", os.path.join(HERE, "raye-repair.py"))
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)


@pytest.fixture
def world(tmp_path, monkeypatch, capsys):
    root = tmp_path / "root"
    monkeypatch.setattr(repair, "ROOT", str(root))

    class World:
        online = True
        code, text = 0, ""
        asked = None

        def add(self, name, files, backup=(), links=None, packager="A <a@archlinux.org>"):
            db = root / f"var/lib/pacman/local/{name}-1:2.0-1"
            db.mkdir(parents=True)
            (db / "desc").write_text(f"%NAME%\n{name}\n\n%VERSION%\n1:2.0-1\n\n%ARCH%\nx86_64\n\n"
                                     f"%PACKAGER%\n{packager}\n\n%VALIDATION%\npgp\n\n")
            (db / "files").write_text("%FILES%\n" + "\n".join(files) + "\n\n%BACKUP%\n"
                                      + "".join(f"{b}\tx\n" for b in backup))
            lines = ["#mtree", "/set type=file uid=0 gid=0 mode=644", "./.PKGINFO time=1.0 size=9 sha256digest=0",
                     "./usr time=1.0 mode=755 type=dir"]
            for path, content in files.items():
                self.write(path, content)
                lines.append(f"./{path.replace(' ', chr(92) + '040')} time=1.0 size={len(content)} "
                             f"sha256digest={hashlib.sha256(content.encode()).hexdigest()}")
            for path, target in (links or {}).items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).symlink_to(target)
                lines.append(f"./{path} time=1.0 mode=777 type=link link={target}")
            with gzip.open(db / "mtree", "wt") as f:
                f.write("\n".join(lines) + "\n")

        def write(self, path, content):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(content)

        def run(self, *args):
            code = repair.main(["repair", *args])
            return code, capsys.readouterr().out.splitlines()
    w = World()
    w.root = root
    monkeypatch.setattr(repair.raye_packages, "repository_of", lambda p: "")
    monkeypatch.setattr(repair, "reachable", lambda a: True if w.online else None)

    def install(targets, total):
        w.asked = targets
        return w.code, w.text
    monkeypatch.setattr(repair, "install", install)
    w.add("shell", {"usr/bin/shell": "program", "usr/share/a name": "x", "etc/shell.conf": "a=1"},
          links={"usr/bin/sh": "shell"})
    w.add("desk", {"usr/lib/Lock.qml": "stock", "usr/share/desk.conf": "b=1"}, backup=["usr/share/desk.conf"])
    return w


def test_nothing_is_wrong(world):
    code, out = world.run()
    assert code == 0 and out[-3:] == ["found 0", "progress 20", "done 0"]
    assert world.asked is None


def test_what_the_owner_changed_is_left_alone(world):
    world.write("etc/shell.conf", "a=2")
    world.write("usr/share/desk.conf", "b=2")
    assert "found 0" in world.run()[1]


def test_a_file_that_raye_swapped_is_no_damage(world):
    os.rename(world.root / "usr/lib/Lock.qml", world.root / "usr/lib/Lock.qml.plasma")
    world.write("usr/lib/Lock.qml", "raye's")
    assert "found 0" in world.run()[1]
    world.write("usr/lib/Lock.qml.plasma", "broken")
    assert "package desk" in world.run("--check")[1]


@pytest.mark.parametrize("path", ["usr/bin/shell", "usr/share/a name", "usr/bin/sh"])
def test_a_missing_file(world, path):
    os.unlink(world.root / path)
    code, out = world.run()
    assert code == 0 and out[-1] == "done 1" and "package shell" in out
    assert world.asked == ["https://archive.archlinux.org/packages/s/shell/shell-1:2.0-1-x86_64.pkg.tar.zst"]


def test_a_changed_file_of_the_same_size(world):
    world.write("usr/bin/shell", "PROGRAM")
    assert "package shell" in world.run("--check")[1]
    assert world.asked is None, "only asked, nothing was put in"


def test_a_download_on_this_pc_is_used(world, monkeypatch):
    os.unlink(world.root / "usr/bin/shell")
    world.online = False
    world.write("var/cache/pacman/pkg/shell-1:2.0-1-x86_64.pkg.tar.zst", "")
    os.unlink(world.root / "var/cache/pacman/pkg/shell-1:2.0-1-x86_64.pkg.tar.zst")
    assert world.run() == (1, ["stage check", "progress 2", "progress 11", "progress 20", "error network"])
    inside = world.root / "x"
    inside.mkdir()
    package = world.root / "var/cache/pacman/pkg/shell-1:2.0-1-x86_64.pkg.tar.zst"
    repair.subprocess.run(["bsdtar", "--zstd", "-cf", package, "-C", inside, "."], check=True)
    assert world.run()[1][-1] == "done 1"
    assert world.asked == [str(package)]


def test_a_download_that_is_damaged_itself_is_not_used(world):
    os.unlink(world.root / "usr/bin/shell")
    world.write("var/cache/pacman/pkg/shell-1:2.0-1-x86_64.pkg.tar.zst", "no package")
    world.run()
    assert world.asked[0].startswith("https://archive.archlinux.org/")


def test_a_package_nobody_offers_is_skipped(world):
    world.add("mine", {"usr/bin/mine": "x"}, packager="Me <me@example.org>")
    os.unlink(world.root / "usr/bin/mine")
    code, out = world.run()
    assert code == 0 and "found 0" in out
    assert "skipped mine" in (world.root / "var/log/raye/repair.log").read_text()


def test_another_install_is_running(world):
    os.unlink(world.root / "usr/bin/shell")
    world.write("var/lib/pacman/db.lck", "")
    code, out = world.run()
    assert code == 1 and out[-1] == "error locked" and world.asked is None


@pytest.mark.parametrize("text,word", [
    ("error: failed to init transaction (unable to lock database)", "locked"),
    ("error: failed retrieving file 'x' from y", "network"),
    ("error: something else", "apt"),
])
def test_what_went_wrong_is_told(world, text, word):
    os.unlink(world.root / "usr/bin/shell")
    world.code, world.text = 1, text
    code, out = world.run()
    assert code == 1 and out[-1] == f"error {word}"
