# SPDX-License-Identifier: GPL-3.0-or-later
"""What Raye Update does when a new package does not fit: asked of the real
pacman, with a system and a repository made of empty packages."""
import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def load(where):
    loader = importlib.machinery.SourceFileLoader("raye_update_arch", os.path.join(HERE, "raye-update"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    module.LISTS, module.PACMAN_DB = where + "/lists", where + "/db"
    return module


class HoldBack(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        for name in ("db/local", "db/sync", "lists/sync", "repo", "bin"):
            os.makedirs(os.path.join(self.dir, name))
        self.write("db/local/ALPM_DB_VERSION", "9\n")
        self.write("pacman.conf", f"[options]\nArchitecture = x86_64\nSigLevel = Never\n"
                                  f"[test]\nServer = file://{self.dir}/repo\n")
        self.write("bin/pacman", f'#!/bin/sh\ncase " $* " in *" --dbpath "*) ;; *) set -- --dbpath {self.dir}/db "$@" ;; esac\n'
                                 f'exec /usr/bin/pacman --config {self.dir}/pacman.conf "$@"\n', 0o755)
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{self.dir}/bin:{path}"
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        self.offered = []

    def write(self, name, text, mode=0o644):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)
        os.chmod(f.name, mode)

    def have(self, name, version, *depends):
        folder = f"db/local/{name}-{version}"
        os.makedirs(os.path.join(self.dir, folder))
        needs = "%DEPENDS%\n" + "\n".join(depends) + "\n\n" if depends else ""
        self.write(folder + "/desc", f"%NAME%\n{name}\n\n%VERSION%\n{version}\n\n%ARCH%\nany\n\n{needs}")
        self.write(folder + "/files", "%FILES%\n")

    def offer(self, name, version, *depends):
        self.write("repo/.PKGINFO", f"pkgname = {name}\npkgver = {version}\nsize = 1\narch = any\n"
                                    + "".join(f"depend = {d}\n" for d in depends))
        repo, file = os.path.join(self.dir, "repo"), f"{name}-{version}-any.pkg.tar.zst"
        subprocess.run(["bsdtar", "-cf", file, "--zstd", ".PKGINFO"], cwd=repo, check=True)
        self.offered.append(file)

    def plan(self):
        repo = os.path.join(self.dir, "repo")
        subprocess.run(["repo-add", "-q", "test.db.tar.gz", *self.offered], cwd=repo, check=True, capture_output=True)
        os.replace(os.path.join(repo, "test.db.tar.gz"), os.path.join(self.dir, "lists/sync/test.db"))
        update = load(self.dir)
        plan, said = update._plan()
        return plan and sorted(p["name"] for p in plan), update._look()[2], said

    def test_all_of_it(self):
        self.have("one", "1-1")
        self.have("two", "1-1", "one=1-1")
        self.offer("one", "2-1")
        self.offer("two", "2-1", "one=2-1")
        self.assertEqual(self.plan(), (["one", "two"], set(), ""))

    def nvidia(self):
        self.have("editor", "1-1")
        self.have("nvidia-utils", "620.1-1")
        self.have("lib32-nvidia-utils", "620.1-1", "nvidia-utils=620.1")
        self.have("nvidia-settings", "620.1-1", "nvidia-utils")
        self.have("linux-raye-nvidia-open", "620.1-1", "nvidia-utils=620.1")
        self.offer("editor", "2-1")
        self.offer("nvidia-utils", "620.2-1")
        self.offer("lib32-nvidia-utils", "620.2-1", "nvidia-utils=620.2")
        self.offer("nvidia-settings", "620.2-1", "nvidia-utils")

    def test_a_driver_before_its_modules_waits(self):
        self.nvidia()
        plan, held, said = self.plan()
        self.assertEqual(plan, ["editor", "nvidia-settings"], said)
        self.assertEqual(held, {"nvidia-utils", "lib32-nvidia-utils"})

    def test_a_driver_with_its_modules_comes(self):
        self.nvidia()
        self.offer("linux-raye-nvidia-open", "620.2-1", "nvidia-utils=620.2")
        self.assertEqual(self.plan()[:2], (["editor", "lib32-nvidia-utils", "linux-raye-nvidia-open",
                                            "nvidia-settings", "nvidia-utils"], set()))

    def test_a_package_that_needs_what_nobody_has_waits(self):
        self.have("one", "1-1")
        self.have("two", "1-1")
        self.offer("one", "2-1", "missing>=3")
        self.offer("two", "2-1")
        self.assertEqual(self.plan()[:2], (["two"], {"one"}))

    def test_nothing_is_left_when_all_has_to_wait(self):
        self.have("library", "1-1")
        self.have("ours", "1-1", "library=1-1")
        self.offer("library", "2-1")
        self.assertEqual(self.plan(), ([], {"library"}, ""))


if __name__ == "__main__":
    unittest.main()
