# SPDX-License-Identifier: GPL-3.0-or-later
"""What Raye Update does when a new package does not fit, when an install was
cut short and when the start partition is full: asked of the real pacman, with
a system and a repository made of empty packages."""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def load(where):
    loader = importlib.machinery.SourceFileLoader("raye_update_arch", os.path.join(HERE, "raye-update"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    module.LISTS, module.PACMAN_DB = where + "/lists", where + "/db"
    module.HALF_IN = where + "/state/half-in"
    module.up.STATE = where + "/state/state.json"
    module.up.BOOT_DIR = where + "/boot"
    module.up.log = lambda text: None
    return module


FULL_BOOT = "error: Partition /boot too full: 61440 blocks needed, 2048 blocks free\n" \
            "error: not enough free disk space\n"
FULL_DISK = "error: Partition / too full: 90000 blocks needed, 10 blocks free\n"


class World(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        for name in ("db/local", "db/sync", "lists/sync", "repo", "bin", "state", "boot"):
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

    def publish(self):
        repo = os.path.join(self.dir, "repo")
        subprocess.run(["repo-add", "-q", "test.db.tar.gz", *self.offered], cwd=repo, check=True, capture_output=True)
        os.replace(os.path.join(repo, "test.db.tar.gz"), os.path.join(self.dir, "lists/sync/test.db"))
        return load(self.dir)

    def plan(self):
        update = self.publish()
        plan, said = update._plan()
        return plan and sorted(p["name"] for p in plan), update._look()[2], said


class HoldBack(World):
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


class Lists(World):
    def test_the_lists_as_they_are(self):
        self.have("one", "1-1")
        self.offer("one", "2-1")
        update = self.publish()
        update.busy = lambda paths=None: False
        update._read_lists = lambda *a: self.fail("read again")
        pending, broken, said = update.up.list_updates(refresh=False)
        self.assertEqual(([p["name"] for p in pending], broken, said), (["one"], None, ""))


class NewRelease(World):
    """Upstream lets PCs with Raye 3 wait for the midnight Raye 4.0 opens."""

    def test_nobody_waits_here(self):
        update = self.publish()
        with open(self.dir + "/os-release", "w") as f:
            f.write('VERSION_ID="3.0"\n')
        update.up.OS_RELEASE, update.up.NEXT_DIR = self.dir + "/os-release", self.dir + "/release"
        state = update.up.load()
        state.pending = [{"name": "raye-base", "from": "1-1", "to": "2-1", "origin": "Raye:4.0/stable"}]
        self.assertFalse(update.up.offers_next(state) or update.up.next_held(state) or update.up.take_next(state))
        self.assertEqual(update.up.prepare_next(), 0)


class CutShort(World):
    def cut(self):
        self.have("one", "1-1")
        self.have("two", "2-1")
        self.offer("one", "2-1")
        self.offer("two", "3-1")
        self.write("db/local/two-2-1/desc", "")
        update = self.publish()
        shutil.copy(self.dir + "/lists/sync/test.db", self.dir + "/db/sync/test.db")
        update.busy = lambda paths=None: False
        return update

    def test_a_package_that_was_half_in_is_not_forgotten(self):
        update = self.cut()
        self.assertTrue(update.cut_short())
        update._pacman = lambda args, *rest: (1, "error: failed retrieving file 'two'")
        self.assertIn("two", update.repair())
        self.assertFalse(os.path.exists(self.dir + "/db/local/two-2-1"))
        self.assertTrue(update.cut_short())
        # pacman does not know it any more, the next update brings it all the same
        self.assertEqual(sorted(p["name"] for p in update._plan()[0]), ["one", "two"])
        self.have("two", "3-1")
        self.assertFalse(update.cut_short())

    def test_one_there_is_no_more_does_not_stop_the_rest(self):
        update = self.cut()
        os.makedirs(self.dir + "/db/local/gone-1-1")
        asked = []
        update._pacman = lambda args, *rest: (asked.append(args[3:]) or 1, "error: failed retrieving file 'two'")
        update.repair()
        self.assertEqual((asked, update.half_in()), ([["two"]], ["two"]))
        self.assertEqual(sorted(p["name"] for p in update._plan()[0]), ["one", "two"])

    def test_repaired(self):
        update = self.cut()

        def pacman(args, *rest):
            self.assertEqual(args, ["-S", "--overwrite", "*", "two"])
            self.have("two", "2-2")
            return 0, ""
        update._pacman = pacman
        state = update.up.load()
        self.assertTrue(update.heal(state))
        self.assertIsNone(state.error)
        self.assertFalse(update.cut_short() or os.path.exists(update.HALF_IN))

    def test_no_room_to_finish_it_is_said_each_time(self):
        update = self.cut()
        for text, code in ((FULL_BOOT, "boot-full"), (FULL_DISK, "no-space")):
            update._pacman = lambda args, *rest: (1, text)
            state = update.up.load()
            self.assertFalse(update.heal(state))
            self.assertEqual((state.phase, state.error["code"]), ("error", code))
            self.assertTrue(update.cut_short())

    def test_the_commands_for_others(self):
        update = self.cut()
        self.assertEqual(update.main(["raye-update", "cut-short"]), 0)
        self.have("two", "3-1")
        os.unlink(self.dir + "/db/local/two-2-1/desc")
        os.unlink(self.dir + "/db/local/two-2-1/files")
        os.rmdir(self.dir + "/db/local/two-2-1")
        self.assertEqual(update.main(["raye-update", "cut-short"]), 1)


class Room(World):
    def boot(self, free, **sizes):
        update = load(self.dir)
        for name, size in sizes.items():
            name = name.replace("_", "-") + (".img" if name.startswith("initramfs") else "")
            with open(os.path.join(self.dir, "boot", name), "wb") as f:
                f.truncate(size << 20)
        update.up.free_bytes = lambda path: free << 20
        return lambda *names: update.no_room_to_start([{"name": n, "from": "1", "to": "2"} for n in names], [])

    def test_a_kernel_takes_the_place_of_the_one_before(self):
        # 16 + 144 MB there: a quarter more, and 20 to spare
        self.assertFalse(self.boot(60, vmlinuz_linux_raye=16, initramfs_linux_raye=144)("linux-raye"))
        self.assertTrue(self.boot(59)("linux-raye", "editor"))
        self.assertFalse(self.boot(59)("linux-raye-headers", "editor"))

    def test_another_kernel_needs_all_of_it(self):
        self.assertTrue(self.boot(170, vmlinuz_linux_raye=16, initramfs_linux_raye=144)("linux"))
        self.assertFalse(self.boot(180)("linux"))

    def test_a_driver_only_makes_the_image_again(self):
        # A driver update can grow the initramfs; leave the same quarter-image
        # margin as a kernel update before allowing its pacman hook to rebuild.
        self.assertFalse(self.boot(56, vmlinuz_linux_raye=16, initramfs_linux_raye=144)("nvidia-utils"))
        self.assertTrue(self.boot(55, vmlinuz_linux_raye=16, initramfs_linux_raye=144)("nvidia-utils"))
        self.assertFalse(self.boot(0)("editor"))

    def test_a_pc_that_starts_from_somewhere_else(self):
        self.assertFalse(self.boot(1)("linux-raye"))

    def test_what_is_full(self):
        update = load(self.dir)
        for text, full in (
                (FULL_BOOT, "boot-full"), (FULL_DISK, "no-space"), ("", ""), ("error: no such package", ""),
                ("install: error writing '/boot/vmlinuz-linux-raye': No space left on device", "boot-full"),
                ("zstd: error 70 : Write error : cannot write block : No space left on device\n"
                 "==> ERROR: Initcpio image generation FAILED: 'zstd' reported an error", "boot-full"),
                ("error: could not extract /usr/bin/x (Write failed: No space left on device)", "no-space")):
            self.assertEqual(update.up.what_is_full(text), full, text)
            state = update.up.load()
            update.up.install_error(state, text)
            self.assertEqual(state.error["code"], full or "install-failed")

    def test_an_image_that_could_not_be_written_is_no_success(self):
        update = load(self.dir)
        said = "zstd: error 70 : No space left on device\n==> ERROR: Initcpio image generation FAILED: 'zstd'\n"
        state = update.up.load()
        state.pending = [{"name": "linux-raye", "from": "1-1", "to": "2-1"}]
        update.up.load = lambda path=None: state
        update.cut_short, update.repair = lambda: False, lambda: ""
        update._options, update._new_lists = lambda: [], update.contextlib.nullcontext
        update._pacman = lambda *a, **k: (0, said)
        self.assertEqual(update.install_packages(None), (False, said))
        update._pacman = lambda *a, **k: (0, "")
        self.assertEqual(update.install_packages(None), (True, ""))


if __name__ == "__main__":
    unittest.main()
