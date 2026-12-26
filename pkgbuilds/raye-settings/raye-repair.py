#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-3.0-or-later
"""Recovery > Repair Raye: put damaged system files back as they came. Files,
apps and settings stay; it removes nothing and updates nothing. Run through
pkexec (org.raye.settings.repair).

  repair            check, then install again what is damaged
  repair --check    only say what that would be

pacman keeps the checksum of every file. A package with a changed or missing
file in /usr or /opt goes in again, at the version it has. /etc and /var are
the owner's. Files Raye swaps for its own have the original beside them, and
that is the one looked at.

The package comes from the downloads on this PC, from its repository while
that has this version, or from Arch's archive, which has them all.

Lines printed, for Settings to show:
  stage check|download|install
  progress <0-100>
  package <name>          (one per damaged package)
  found <count>
  done <count>
  error network|locked|apt
All that pacman said goes to /var/log/raye/repair.log.
"""
import concurrent.futures
import fnmatch
import gzip
import hashlib
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/usr/lib/raye")
import raye_packages  # noqa: E402

ROOT = ""  # the tests put a folder here
LOG = "/var/log/raye/repair.log"
CACHE = "/var/cache/pacman/pkg"
LOCK = "/var/lib/pacman/db.lck"
ARCHIVE = "https://archive.archlinux.org/packages"
SETTINGS_ENTRY = "usr/share/applications/systemsettings.desktop"


def say(text):
    print(text, flush=True)


def log(text):
    try:
        os.makedirs(os.path.dirname(ROOT + LOG), exist_ok=True)
        with open(os.open(ROOT + LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a") as f:
            f.write(text.rstrip("\n") + "\n")
    except OSError:
        pass


def entries(package):
    """(path, fields) of each file pacman has a checksum of, and each link."""
    try:
        with gzip.open(os.path.join(package.folder, "mtree"), "rt", encoding="utf-8",
                       errors="surrogateescape") as f:
            lines = f.read().splitlines()
    except (OSError, EOFError):
        return
    usual = {}
    for line in lines:
        words = line.split()
        if not words or words[0][0] == "#":
            continue
        fields = dict(w.split("=", 1) for w in words[1:] if "=" in w)
        if words[0] == "/set":
            usual.update(fields)
        elif words[0].startswith("./"):
            yield _plain(words[0][2:]), {**usual, **fields}


def _plain(text):
    """mtree writes unusual bytes as \\ooo"""
    return re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]),
                  text.encode("utf-8", "surrogateescape")).decode("utf-8", "surrogateescape")


def original(path):
    """Where the package's own file is when Raye's has taken its place."""
    full = f"{ROOT}/{path}"
    for ending in (".plasma", ".kde"):
        if os.path.lexists(full + ending):
            return full + ending
    if path == SETTINGS_ENTRY and not os.path.lexists(full):
        kept = f"{ROOT}/usr/share/raye-settings/kde/systemsettings.desktop"
        if os.path.exists(kept):
            return kept
    return full


def whole(path, fields):
    full = original(path)
    try:
        if fields.get("type") == "link":
            return os.readlink(full) == _plain(fields.get("link", ""))
        if "size" in fields and os.lstat(full).st_size != int(fields["size"]):
            return False
        if "sha256digest" not in fields:
            return os.path.lexists(full)
        with open(full, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == fields["sha256digest"]
    except OSError:
        return False


def left_out():
    """What the owner told pacman not to put on this PC."""
    if ROOT:
        return []
    r = subprocess.run(["/usr/bin/pacman-conf", "NoExtract"], capture_output=True, text=True)
    return r.stdout.split()


def damage(package, skip=()):
    """The first damaged file of a package, or None"""
    own = set(package.config_files())
    for path, fields in entries(package):
        if (not path.startswith(("usr/", "opt/")) or path in own
                or fields.get("type") not in ("file", "link")
                or any(fnmatch.fnmatch(path, s) for s in skip)):
            continue
        if not whole(path, fields):
            return path
    return None


def damaged(packages):
    skip = left_out()
    found, last = [], 2
    say("stage check")
    say("progress 2")
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        work = pool.map(lambda p: damage(p, skip), packages)
        for n, (package, path) in enumerate(zip(packages, work), 1):
            now = 2 + 18 * n // len(packages)
            if now > last:
                last = now
                say(f"progress {now}")
            if path:
                log(f"{package.name}: /{path} is not as it came")
                found.append(package)
    return found


def cached(package):
    """The package among the downloads of this PC, if it can be read."""
    start = f"{package.name}-{package.version}-{package.first('ARCH')}.pkg.tar."
    try:
        names = sorted(os.listdir(ROOT + CACHE))
    except OSError:
        return ""
    for name in names:
        if name.startswith(start) and not name.endswith((".sig", ".part")):
            path = f"{ROOT}{CACHE}/{name}"
            if subprocess.run(["/usr/bin/bsdtar", "-tf", path], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0:
                return path
    return ""


def addresses(package):
    """Where this very version can be downloaded."""
    out = []
    if raye_packages.repository_of(package):
        r = subprocess.run(["/usr/bin/pacman", "-Sddp", "--print-format", "%l", package.name],
                           capture_output=True, text=True, env={"LC_ALL": "C", "PATH": "/usr/bin"})
        out += [u for u in r.stdout.split() if u.startswith("https://")]
    if package.first("PACKAGER").endswith("@archlinux.org>") and "pgp" in package.desc.get("VALIDATION", []):
        name = package.name
        out.append(f"{ARCHIVE}/{name[0]}/{name}/{name}-{package.version}-{package.first('ARCH')}.pkg.tar.zst")
    return out


def reachable(address):
    """Is it there? None when nothing answered."""
    request = urllib.request.Request(address, method="HEAD", headers={"User-Agent": "raye-repair"})
    try:
        with urllib.request.urlopen(request, timeout=20):
            return True
    except urllib.error.HTTPError:
        return False
    except OSError:
        return None


def install(targets, total):
    """pacman puts the packages in again; its lines become our progress."""
    command = ["/usr/bin/pacman", "-U", "--noconfirm", "--noprogressbar", "--", *targets]
    log("$ " + " ".join(command))
    p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="replace", env={"LC_ALL": "C", "PATH": "/usr/bin", "HOME": "/root"})
    done, text = 0, ""
    for line in p.stdout:
        log(line)
        text += line
        if line.startswith(("reinstalling ", "installing ")):
            if not done:
                say("stage install")
            done += 1
            say(f"progress {min(99, 60 + 39 * done // total)}")
    return p.wait(), text


def main(argv):
    if argv[1:] not in ([], ["--check"]):
        print("usage: repair [--check]", file=sys.stderr)
        return 2
    try:
        os.unlink(ROOT + LOG)
    except OSError:
        pass
    found = damaged(list(raye_packages.installed(ROOT).values()))
    targets, offline, download = [], False, False
    for package in found:
        target = cached(package)
        if not target:
            for address in addresses(package):
                there = reachable(address)
                offline = offline or there is None
                if there:
                    target, download = address, True
                    break
        if not target:
            log(f"skipped {package.name}: {package.version} cannot be downloaded")
            continue
        targets.append(target)
        say(f"package {package.name}")
    if offline and not targets:
        say("error network")
        return 1
    say(f"found {len(targets)}")
    say("progress 20")
    if argv[1:] or not targets:
        say("done 0")
        return 0
    if os.path.lexists(ROOT + LOCK):
        say("error locked")
        return 1
    if download:
        say("stage download")
    code, text = install(targets, len(targets))
    if code != 0:
        say("error " + ("locked" if "unable to lock database" in text
                        else "network" if "failed retrieving file" in text or "download library error" in text
                        else "apt"))
        return 1
    say("progress 100")
    say(f"done {len(targets)}")
    return 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(main(sys.argv))
