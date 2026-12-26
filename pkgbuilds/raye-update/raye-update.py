#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Raye Update with pacman.

The program is upstream's raye_update.py, unchanged: the state file, the
pause, active hours, the wait for a game, a metered network or a battery,
firmware, the install at start-up and its screen. This file puts pacman in
the place of apt, one function at a time, so Settings, the Start menu and the
notices read the same state and call the same commands.

What differs, because Arch differs:

- The lists are read into a folder of Raye Update's own (LISTS). The lists of
  the system change together with its packages, or "pacman -S" in a terminal
  would mix a new package into an old system.
- Updates belong together: with one that needs a restart in the set, the
  whole set installs at the next start.
- An install that was cut short is done again as a whole, over what is there.
- pacman refuses a whole update when one new package does not fit what is
  installed, such as an NVIDIA driver newer than the modules for the Raye
  kernel. Like apt, this holds back that one and what goes with it.
"""

import contextlib
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import raye_update as up  # noqa: E402

PACMAN_DB = "/var/lib/pacman"
PACMAN_LOG = "/var/log/pacman.log"
LISTS = "/var/lib/raye-update/lists"
CONFIGS = "/run/raye-update/pacman"
QUIET = ["--noconfirm", "--noprogressbar", "--color", "never"]
BUSY = "unable to lock database: another install is under way"

# What only takes effect at a restart, or breaks what runs when it changes
# under it: the kernel and its modules, the boot loader, the C library,
# systemd, the bus, the graphics drivers and the desktop itself.
OFFLINE = re.compile(
    r"^(linux(-raye|-lts|-zen|-hardened|-rt)?(-headers)?$|linux-firmware|.*-ucode$|.*-dkms$|"
    r"(lib32-)?nvidia-|(linux-)?raye-nvidia|grub$|shim|mkinitcpio|plymouth|"
    r"(lib32-)?(glibc|gcc-libs|libgcc|libstdc\+\+|mesa|libdrm|libglvnd|wayland)$|"
    r"(lib32-)?(systemd|dbus)|vulkan-|lib32-vulkan-|"
    r"qt6-|kwin|plasma|sddm|xorg-xwayland$|libinput$|layer-shell-qt$|"
    r"polkit$|pam$|cryptsetup$|device-mapper$|btrfs-progs$|pacman$|"
    r"raye-(base|files|polkit-agent|shell|style|theme|tuning)$)")
OFFLINE_GROUPS = ("kf6", "plasma")
# after an install at start-up: a real restart, not just on to the desktop
RESTART = re.compile(r"^(linux(-raye|-lts|-zen|-hardened|-rt)?$|(lib32-)?nvidia-|"
                     r"(linux-)?raye-nvidia|.*-dkms$|"
                     r"grub$|shim|glibc$|systemd$|dbus|linux-firmware|.*-ucode$)")
KERNEL = re.compile(r"^linux(-raye|-lts|-zen|-hardened|-rt)?(-headers)?$")
DRIVER = re.compile(r"^((lib32-)?nvidia-|(linux-)?raye-nvidia|linux-firmware|.*-ucode$|.*-dkms$)")
BREAKS = re.compile(r"^:: installing (\S+) \(.*\) breaks dependency ", re.M)
NEEDS = re.compile(r"""(?:cannot resolve "[^"]*", a dependency of "|"""
                   r"""unable to satisfy dependency '[^']*' required by )([^\s"]+)""")
PACKAGE_FILE = re.compile(r"\.pkg\.tar(\.\w+)?(\.sig|\.part)?$")
_STEP = re.compile(r"^(upgrading|installing|reinstalling|downgrading|removing) (\S+)\.\.\.")
_HOOK = re.compile(r"^\(\s*(\d+)/(\d+)\) (.*)$")
_LOG_LINE = re.compile(r"^\[(\S+)\] \[ALPM\] (upgraded|downgraded) (\S+) \(")
# the packages are the first part of the bar, what runs after them the rest
PACKAGES_SHARE = 80


# --- pacman at work -----------------------------------------------------------

def _lock_file():
    return os.path.join(PACMAN_DB, "db.lck")


def _held(path):
    """Some program has this file open. pacman keeps its lock open for as
    long as it works, so a lock nobody holds is left over from a cut."""
    for link in glob.iglob("/proc/[0-9]*/fd/*"):
        try:
            if os.readlink(link) == path:
                return True
        except OSError:
            continue
    return False


def busy(paths=None):
    return os.path.lexists(_lock_file()) and _held(os.path.realpath(_lock_file()))


def is_lock_error(text):
    return "unable to lock database" in (text or "")


def broken_entries():
    """Folders of pacman's database without a description: the package that
    was going in when the power went."""
    local = os.path.join(PACMAN_DB, "local")
    found = []
    for name in up._listdir(local):
        folder = os.path.join(local, name)
        if not os.path.isdir(folder):
            continue
        try:
            whole = os.stat(os.path.join(folder, "desc")).st_size > 0
        except OSError:
            whole = False
        if not whole:
            found.append(name)
    return found


def cut_short():
    if busy():
        return False
    return os.path.lexists(_lock_file()) or bool(broken_entries())


def repair():
    """Finish what was cut short: the leftover lock goes, and a package that
    was half in goes in again from the lists the system has."""
    if busy():
        return
    with contextlib.suppress(OSError):
        os.unlink(_lock_file())
    names = set()
    for entry in broken_entries():
        names.add(entry.rsplit("-", 2)[0])
        shutil.rmtree(os.path.join(PACMAN_DB, "local", entry), ignore_errors=True)
    if names:
        rc, out = _pacman(["-S", "--overwrite", "*", *sorted(names)])
        up.log("raye-update: put in again after an install that was cut short: "
               + ", ".join(sorted(names)) + ("" if rc == 0 else f" (failed: {out[-300:]})"))


def heal(state):
    if cut_short():
        up.log("raye-update: an earlier update was interrupted, repairing it")
        repair()
    return True


# --- reading the lists --------------------------------------------------------

@contextlib.contextmanager
def _lists():
    """LISTS, for one run at a time, next to what is installed."""
    os.makedirs(os.path.join(LISTS, "sync"), mode=0o755, exist_ok=True)
    os.chmod(LISTS, 0o755)
    fd = os.open(os.path.join(LISTS, ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(LISTS, "db.lck"))
        local = os.path.join(LISTS, "local")
        if not os.path.islink(local):
            os.symlink(os.path.join(PACMAN_DB, "local"), local)
        yield ["--dbpath", LISTS, "--logfile", "/dev/null"]
    finally:
        os.close(fd)


def configured():
    """{repository: its part of pacman's configuration}, and the general part."""
    rc, out, err = up.run(["pacman-conf"], timeout=60)
    general, repos, current = "", {}, None
    for line in out.splitlines():
        section = re.match(r"^\[(.+)\]$", line)
        if section:
            current = section.group(1)
            if current != "options":
                repos[current] = ""
        elif current == "options":
            general += line + "\n"
        elif current:
            repos[current] += line + "\n"
    return "[options]\n" + general, repos


def _address(part):
    m = re.search(r"^Server = (.*)$", part, re.M)
    return m.group(1) if m else ""


def _problem(text):
    if re.search(r"signature|unknown trust|key .* could not|PGP", text, re.I):
        return "unsigned"
    if re.search(r"\b404\b|not found|No such file|could not (be found|open file)", text, re.I):
        return "missing"
    if re.search(r"invalid or corrupted|unrecognized archive", text, re.I):
        return "invalid"
    if re.search(r"resolve|connect|timed? ?out|unreachable|Operation too slow|no servers", text, re.I):
        return "offline"
    return "unknown"


def _read_lists(on_percent, timeout):
    """Read each repository on its own, so one that is down is named and
    does not stop the others. ([{"uri", "problem"}], how many there are, text)."""
    general, repos = configured()
    os.makedirs(CONFIGS, mode=0o755, exist_ok=True)
    broken, text = [], ""
    with _lists() as where:
        for i, (name, part) in enumerate(repos.items(), 1):
            config = os.path.join(CONFIGS, f"{i}.conf")
            with open(config, "w") as f:
                f.write(f"{general}[{name}]\n{part}")
            rc, out, err = up.run(["pacman", "--config", config, *where, *QUIET, "-Sy"],
                                  timeout=timeout)
            if rc != 0:
                broken.append({"uri": _address(part) or name, "problem": _problem(out + err)})
                text += out + err
            if on_percent:
                on_percent(int(i * 100 / len(repos)))
        wanted = {f"{name}.{end}" for name in repos for end in ("db", "db.sig", "files", "files.sig")}
        for name in up._listdir(os.path.join(LISTS, "sync")):
            if name not in wanted:         # a repository that was taken out
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(LISTS, "sync", name))
    return broken, len(repos), text


def installed():
    """{name: version} of what is installed."""
    out = up.run(["pacman", "-Q", "--color", "never"], timeout=120)[1]
    return dict(line.split(" ", 1) for line in out.splitlines() if " " in line)


def _tied_to(name, where, have):
    """The installed packages whose new version asks for a certain version of
    this one: pacman would bring it along again for them."""
    def ask(*what):
        return up.run(["pacman", *where, "--color", "never", *what], timeout=120)[1]
    users = {u for line in re.findall(r"^Required By +: (.*)$", ask("-Sii", name), re.M)
             for u in line.split()} & have.keys()
    tied = set()
    for block in ask("-Si", *sorted(users)).split("\n\n") if users else ():
        who = re.search(r"^Name +: (\S+)$", block, re.M)
        needs = re.search(r"^Depends On +: (.*)$", block, re.M)
        if who and needs and re.search(rf"(^|\s){re.escape(name)}[<>=]", needs.group(1)):
            tied.add(who.group(1))
    return tied


def _look():
    """(what pacman would do or None, what it said, the packages that wait
    until they fit)."""
    held, have = set(), None
    with _lists() as where:
        while True:
            rc, out, err = up.run(["pacman", *where, *QUIET, "-Sup", *_without(held),
                                   "--print-format", "raye:%r|%n|%v|%s|%f"], timeout=600)
            if rc == 0:
                return out, "", held
            said = out + err
            have = have or installed()
            broken = set(BREAKS.findall(said))
            more = broken | set(NEEDS.findall(said))
            for name in broken & held:
                more |= _tied_to(name, where, have)
            more = (more & have.keys()) - held
            if not more:
                return None, said, set()
            held |= more


def _without(held):
    return ["--ignore", ",".join(sorted(held))] if held else []


def _plan():
    """What an update would bring by the lists read last.
    (packages or None, what pacman said)."""
    out, said, _ = _look()
    if out is None:
        return None, said
    plan = []
    for line in out.splitlines():
        if line.startswith("raye:"):
            repo, name, version, size, file = line[5:].split("|", 4)
            plan.append({"repo": repo, "name": name, "to": version, "size": int(size), "file": file})
    return plan, ""


def classify(name, _origins=()):
    if KERNEL.match(name):
        return "kernel"
    return "driver" if DRIVER.match(name) else "system"


def list_updates(on_percent=None, timeout=3600):
    if busy():
        return None, None, BUSY
    broken, count, text = _read_lists(on_percent, timeout)
    if count and len(broken) >= count:
        return None, broken, text
    if busy():
        return None, None, BUSY            # it changes what is installed right now
    plan, said = _plan()
    if plan is None:
        return None, broken, said
    have = installed()
    return [{"name": p["name"], "from": have.get(p["name"], ""), "to": p["to"],
             "origin": p["repo"], "kind": classify(p["name"]), "restart": True}
            for p in plan], broken, ""


def classify_error(text):
    text = text or ""
    if re.search(r"No space left|not enough free disk space|too full", text):
        return "no-space"
    if re.search(r"are in conflict|unresolvable package conflicts|could not satisfy dependencies|"
                 r"breaks dependency|unable to satisfy dependency", text):
        return "broken"
    if re.search(r"signature|invalid or corrupted", text):
        return "server"
    if re.search(r"conflicting files|exists in filesystem|failed to commit", text) \
            and "retriev" not in text:
        return "install-failed"
    if re.search(r"resolve host|resolve hostname|unreachable|Couldn't connect|Could not connect|"
                 r"Failed to connect|no servers", text):
        return "no-internet"
    if re.search(r"failed retrieving|failed to (retrieve|synchronize)|returned error|timed? ?out", text):
        return "server"
    return "unknown"


def failing_package(text):
    """The package pacman names when an install fails, or ""."""
    for pattern in (r"^error: (?:problem occurred while upgrading|could not commit|failed to upgrade) (\S+)",
                    r"^(\S+): \S+ exists in filesystem"):
        m = re.search(pattern, text or "", re.M)
        if m:
            return m.group(1).strip("':")
    return ""


# --- the download -------------------------------------------------------------

def bytes_to_download():
    plan, _ = _plan()
    return sum(p["size"] for p in plan or ())


def cached_set(pending):
    """All of it or nothing: a part of an update is not an update on Arch."""
    plan, _ = _plan()
    if plan is None or any(p["size"] for p in plan):
        return None
    have = {(p["name"], p["to"]) for p in plan}
    return [p for p in pending if (p["name"], p["to"]) in have]


def _arrived(files):
    """Bytes of these files in the cache so far. pacman downloads in a
    folder of its own there and moves each file out when it is whole."""
    total = 0
    folders = [up.ARCHIVES, *glob.glob(os.path.join(up.ARCHIVES, "download-*"))]
    for name in files:
        for folder in folders:
            for path in (os.path.join(folder, name), os.path.join(folder, name + ".part")):
                with contextlib.suppress(OSError):
                    total += os.stat(path).st_size
                    break
    return total


def fetch(state, total, timeout):
    state.phase, state.waitReason = "downloading", ""
    state.downloadedBytes = 0
    up.save_run(state)
    plan, _ = _plan()
    files = [p["file"] for p in plan or () if p["size"]]
    done = threading.Event()
    meter = up.SpeedMeter(state)

    def follow():
        last = (0, up.clock())
        while not done.wait(0.5):
            got = min(total, _arrived(files))
            state.downloadedBytes = got
            meter.update(got)
            now = up.clock()
            if (got - last[0]) * 50 >= total or now - last[1] >= 2:
                last = (got, now)
                up.save_run(state)
    watcher = threading.Thread(target=follow, daemon=True)
    watcher.start()
    try:
        waits = _without(_look()[2])
        with _lists() as where:
            rc, out, err = up.run(["pacman", *where, *QUIET, "--cachedir", up.ARCHIVES, "-Suw", *waits],
                                  timeout=timeout or 6 * 3600)
        return rc, out + err
    finally:
        done.set()
        watcher.join(5)
        meter.stop()


def clean_downloads(keep=(), archives=None):
    archives = archives or up.ARCHIVES
    if busy():
        return 0
    keep = set(keep)
    removed = 0
    for name in up._listdir(archives):
        if PACKAGE_FILE.search(name) and name.rsplit("-", 3)[0] not in keep:
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(archives, name))
                removed += 1
    for folder in glob.glob(os.path.join(archives, "download-*")):
        shutil.rmtree(folder, ignore_errors=True)     # what a cut download left behind
    return removed


# --- the install --------------------------------------------------------------

def offline_names(pending):
    out = up.run(["pacman", "--dbpath", LISTS, "--color", "never", "-Sg", *OFFLINE_GROUPS],
                 timeout=60)[1]
    desktop = {line.split(" ", 1)[1].strip() for line in out.splitlines() if " " in line}
    return {p["name"] for p in pending
            if p.get("origin") == "raye" or p["name"] in desktop or OFFLINE.match(p["name"])}


def live_set(pending, pins=None, offline=None, cached=False):
    """What can install while the PC is in use: everything, or nothing."""
    waits = offline_names(pending) if offline is None else offline
    return set() if waits else {p["name"] for p in pending}


@contextlib.contextmanager
def _new_lists():
    """The lists the download was made from become the system's own for the
    install. Given back when nothing was installed."""
    system, before = os.path.join(PACMAN_DB, "sync"), installed()
    os.makedirs(system, mode=0o755, exist_ok=True)
    kept = os.path.join(LISTS, "before")
    shutil.rmtree(kept, ignore_errors=True)
    os.makedirs(kept)
    ours, moved = os.path.join(LISTS, "sync"), []
    for name in up._listdir(ours):
        new, old = os.path.join(ours, name), os.path.join(system, name)
        with contextlib.suppress(OSError):
            if os.stat(old).st_mtime > os.stat(new).st_mtime:
                continue                   # someone updated in a terminal since
        if os.path.exists(old):
            shutil.copy2(old, os.path.join(kept, name))
        shutil.copy2(new, old + ".raye")
        os.replace(old + ".raye", old)
        moved.append(name)
    try:
        yield
    finally:
        if installed() == before:
            for name in moved:
                old = os.path.join(system, name)
                if os.path.exists(os.path.join(kept, name)):
                    shutil.copy2(os.path.join(kept, name), old + ".raye")
                    os.replace(old + ".raye", old)
                else:
                    with contextlib.suppress(OSError):
                        os.unlink(old)
        shutil.rmtree(kept, ignore_errors=True)


def _unsigned():
    """A package without a signature, from a source that allows it: pacman
    wants the network again to look for one, and there is none at start-up.
    Such a source is told not to look, for this install only. One that asks
    for signatures is never touched. The options for pacman."""
    general, repos = configured()
    lacking = {p["repo"] for p in _plan()[0] or ()
               if not os.path.exists(os.path.join(up.ARCHIVES, p["file"] + ".sig"))}
    changed = False
    for name in lacking & set(repos):
        level = re.findall(r"^SigLevel = Package(Required|Optional|Never)$", repos[name], re.M) \
            or re.findall(r"^SigLevel = Package(Required|Optional|Never)$", general, re.M)
        if level[-1:] == ["Optional"]:
            repos[name] += "SigLevel = PackageNever\n"
            changed = True
    if not changed:
        return []
    os.makedirs(CONFIGS, mode=0o755, exist_ok=True)
    config = os.path.join(CONFIGS, "install.conf")
    with open(config, "w") as f:
        f.write(general + "".join(f"[{name}]\n{part}" for name, part in repos.items()))
    return ["--config", config]


def _options():
    """For an install of what was downloaded."""
    return [*_unsigned(), *_without(_look()[2])]


def _pacman(args, on_step=None, on_percent=None, count=0):
    """Run pacman on the system. on_step(name) as each package or closing
    step starts. (return code, the last lines)."""
    try:
        p = subprocess.Popen(["pacman", *QUIET, "--cachedir", up.ARCHIVES, *args],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, env={**os.environ, **up.APT_ENV})
    except OSError as e:
        return 127, str(e)
    tail, started, closing = [], 0, False
    for raw in p.stdout:
        line = raw.decode(errors="replace")
        tail.append(line)
        del tail[:-60]
        step, hook = _STEP.match(line), _HOOK.match(line)
        closing = closing or line.startswith(":: Running post-transaction hooks")
        percent = None
        if step:
            if on_step:
                on_step(step.group(2))
            percent = min(started, count) * PACKAGES_SHARE / max(1, count)
            started += 1
        elif hook and closing:
            if on_step:
                on_step(hook.group(3))
            percent = PACKAGES_SHARE + (int(hook.group(1)) - 1) * (100 - PACKAGES_SHARE) / int(hook.group(2))
        if percent is not None and on_percent:
            on_percent(int(percent))
    return p.wait(), "".join(tail)


def install_packages(on_percent, followups=None, on_item=None):
    """The install at start-up. (it went well, what pacman said last)."""
    state = up.load()
    again = state.installAttempts > 1 or cut_short()
    repair()
    names = [p["name"] for p in state.pending]
    if not names:
        return True, ""
    options = _options()
    with _new_lists():
        if again:
            # files may be cut in the middle: the whole set once more
            rc, out = _pacman([*options, "-Su", "--overwrite", "*", *names], on_item, on_percent, len(names))
        else:
            rc, out = _pacman([*options, "-Su"], on_item, on_percent, len(names))
        if rc != 0 and not again:
            up.log(f"raye-update: the first try failed, once more: {out[-600:]}")
            repair()
            rc, more = _pacman([*options, "-Su"], on_item, on_percent, len(names))
            out = more if rc == 0 else out + more
    return rc == 0, out


def install_live(state, pins, offline, now):
    live = live_set(state.pending, offline=offline)
    if not live or cached_set(state.pending) is None:
        up.mark_restart(state.pending)
        state.needsRestart = up.restart_left(state)
        return state
    state.phase, state.installPercent = "installing", 0
    for p in state.pending:
        p["state"] = "queued"
    up.save_run(state)
    point = up.restore_point_before(now)
    current = []

    def finished():
        for p in current:
            p["state"] = "installed"
        current.clear()

    def on_step(name):
        finished()
        current.extend(p for p in state.pending if p["name"] == name)
        for p in current:
            p["state"] = "installing"

    def on_percent(percent):
        state.installPercent = max(state.installPercent, percent)
        up.save_run(state)
    if point:
        up.APT_ENV["SNAP_PAC_SKIP"] = "y"
    try:
        options = _options()
        with _new_lists():
            rc, out = _pacman([*options, "-Su"], on_step, on_percent, len(state.pending))
    finally:
        up.APT_ENV.pop("SNAP_PAC_SKIP", None)
    up.restore_point_after(point)
    up.clear_marks(state)
    state.installPercent = 0
    if rc != 0 and is_lock_error(out):
        state.phase = "ready"
        return state
    if rc != 0:
        up.log(f"raye-update: updates could not install in use, they wait for a restart: {out[-400:]}")
        repair()
    left = still_pending(state.pending) if rc != 0 else []
    for p in left:
        p["restart"] = True
    gone = sorted(live - {p["name"] for p in left})
    state.lastInstall = {"time": now if now is not None else up.time.time(),
                         "count": len(gone), "firmware": 0, "ok": rc == 0, "packages": gone}
    state.pending, state.count = left, len(left)
    state.kernelChange = any(p["kind"] == "kernel" for p in left)
    if rc == 0:
        for what in (up.relaunch_updated_apps, up.restart_user_units):
            try:
                what(set(gone))
            except Exception as e:         # noqa: BLE001 - never let this fail the install
                up.log(f"raye-update: after the install: {e}")
        clean_downloads()
    if left or state.firmware:
        state.phase, state.readyId = "ready", up.ready_key(left, state.firmware)
        state.needsRestart = True
        if rc != 0:
            state.lastInstall["restartSet"] = state.readyId
    else:
        state.phase, state.readyId, state.needsRestart = "idle", "", False
        state.totalBytes = state.downloadedBytes = 0
    return state


def install_offline(state, now=None, link=None, target=None):
    # one pair of restore points, Raye Update's own
    if os.path.exists(up.SNAPPER_CONFIG):
        up.APT_ENV["SNAP_PAC_SKIP"] = "y"
    return _install_offline(state, now, link, target)


def still_pending(pending):
    have = installed()
    return [p for p in pending if have.get(p["name"]) != p["to"]]


def boot_files():
    found = _boot_files()
    for path in glob.glob(os.path.join(up.BOOT_DIR, "initramfs-*.img")):
        with contextlib.suppress(OSError):
            st = os.stat(path)
            found[path] = (st.st_size, st.st_mtime_ns)
    return found


# --- a restart that is due ----------------------------------------------------

def installed_since_boot(log=None, since=None, installed=None):
    """What pacman upgraded since the PC started that only takes effect at
    a restart."""
    import datetime
    since = up.restart_since() if since is None else since
    names = []
    try:
        with open(log or PACMAN_LOG, errors="replace") as f:
            for line in f:
                m = _LOG_LINE.match(line)
                if not m:
                    continue
                try:
                    when = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S%z").timestamp()
                except ValueError:
                    continue
                if when >= since:
                    names.append({"name": m.group(3)})
    except OSError:
        return []
    return sorted(offline_names(names))


# --- what a person can read ---------------------------------------------------

def diagnostic(state, now=None):
    now = up.time.time() if now is None else now
    have, last = installed(), state.lastInstall or {}
    lines = ["Raye Update diagnostic", f"Written: {up._when(now)}", "Versions:"]
    lines += [f"  {name} {have[name]}" for name in
              ("raye-update", "raye-settings", "raye-theme", "raye-shell", "raye-base",
               "raye-store", "linux-raye", "pacman") if name in have]
    lines.append(f"Phase: {state.phase}" + (f" ({state.waitReason})" if state.waitReason else ""))
    if state.error:
        detail = (state.error.get("detail") or "").strip().splitlines()
        lines.append(f"Error: {state.error.get('code')}" + (f": {detail[-1][:200]}" if detail else ""))
    lines += [f"Last check: {up._when(state.lastCheck)}",
              f"Last install: {up._when(last.get('time'))}, {last.get('count', 0)} packages, "
              f"{'ok' if last.get('ok') else 'failed' if last else '-'}",
              f"Armed: {state.armed.get('then') if state.armed else 'no'}; start-up install link: "
              f"{'yes' if os.path.lexists(up.OFFLINE_LINK) else 'no'}; tries: {state.installAttempts}",
              f"Pending: {state.count}, downloaded: {'yes' if state.readyId else 'no'}, "
              f"restart needed: {'yes' if state.needsRestart else 'no'}"]
    lines += [f"  {p.get('name')} {p.get('from') or '-'} -> {p.get('to')}" for p in state.pending[:30]]
    if len(state.pending) > 30:
        lines.append(f"  ... {len(state.pending) - 30} more")
    lines.append("pacman: " + ("at work" if os.geteuid() == 0 and busy() else
                               "cut short" if os.geteuid() == 0 and cut_short() else "fine"))
    lines += [f"Could not be read: {b['uri']} ({b['problem']})" for b in state.brokenSources]
    out = up.run(["journalctl", "-u", "raye-update*", "-n", "25", "--no-pager", "-o", "cat"],
                 timeout=60)[1]
    lines += ["Recent log:", *("  " + line[:300] for line in out.splitlines()[-25:])]
    return "\n".join(lines) + "\n"


def archive_check(_args):
    """Raye's own packages come from the repository called raye."""
    part = configured()[1].get("raye", "")
    problems = [] if _address(part) else ["no-source"]
    print(json.dumps({"uri": _address(part), "problems": problems}, indent=2))
    return 1 if problems else 0


def channel_command(args):
    """There is one channel. The Insider page reads and sets it here."""
    if args in ([], ["status"]):
        print(json.dumps({"channel": "stable", "suite": "", "channels": ["stable"], "source": ""},
                         indent=2))
        return 0
    if args[:2] == ["set", "stable"]:
        return 0
    print("raye-update: Raye Arch has the stable channel only", file=sys.stderr)
    return 1


# --- in the place of apt ------------------------------------------------------

_boot_files, _install_offline = up.boot_files, up.install_offline

up.ARCHIVES = "/var/cache/pacman/pkg"
up.SELF_FIRST = False
up.LOCALE_FILES = ("/etc/locale.conf",)
up.RESTART_PACKAGES = RESTART
up._SLOW_ITEM = re.compile(r"^(linux|mkinitcpio|Updating linux|.*initcpios|.*DKMS|grub|.*snapshot)", re.I)

for name, function in {
        "archive_check": archive_check,
        "arm_broken": lambda *a, **k: False,
        "boot_files": boot_files,
        "bytes_to_download": bytes_to_download,
        "cached_set": cached_set,
        "cached_set_plan": lambda: [],
        "channel_command": channel_command,
        "classify": classify,
        "classify_error": classify_error,
        "clean_downloads": clean_downloads,
        "diagnostic": diagnostic,
        "dpkg_busy": busy,
        "dpkg_half_configured": cut_short,
        "drop_store_apps": lambda state: False,      # the Store's apps are Flatpaks
        "failing_package": failing_package,
        "heal": heal,
        "hold_store_apps": lambda state: None,
        "install_offline": install_offline,
        "install_packages": install_packages,
        "installed_since_boot": installed_since_boot,
        "is_lock_error": is_lock_error,
        "is_store_app": lambda p, owned: False,
        "list_updates": list_updates,
        "live_set": live_set,
        "obsolete_plan": lambda coming=(): [],
        "offline_names": offline_names,
        "pins_file": lambda pending, offline: contextlib.nullcontext([]),
        "remove_obsolete": lambda: None,
        "repair_dpkg": repair,
        "split_raye_sources": lambda pending, installed=None: set(),
        "still_pending": still_pending,
        "store_owned_names": lambda path=None: set(),
        "swap_left_over": lambda swap=True: False,
        "whole_raye_sources": lambda pending, offline, cached=False, extra=(): set(offline),
        "_fetch": fetch,
        "_install_live": install_live,
        "_refresh_insider_source": lambda: None}.items():
    if not hasattr(up, name):
        raise SystemExit(f"raye-update: upstream has no {name} any more")
    setattr(up, name, function)

if __name__ == "__main__":
    sys.exit(up.main(sys.argv))
