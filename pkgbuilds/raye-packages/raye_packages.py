#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-3.0-or-later
"""What pacman knows about the installed packages, for Raye's programs.

Raye Settings, the Store and the password prompt ask dpkg and apt which
package a file is from, how large it is, what needs it and who made it. Here
the answers come from pacman's own files, in the form those programs read:

  raye-dpkg-query -S FILE...              the package each file is from
  raye-dpkg-query -W -f=FORMAT [NAME...]  a line for each package
  raye-dpkg-query -L NAME                 the files of a package
  raye-apt-cache depends --recurse NAME...
                                          all that these packages need
  raye-apt-get --simulate remove NAME     all that would leave with it
  raye-ubuntu-drivers devices             the graphics cards there is another
                                          driver for, and the drivers
  raye-packages publisher FILE            who made it; nothing when unknown

A NAME can be a pattern, such as 'linux-raye*'.

It only reads, and anyone may run it. RAYE_PACKAGES_ROOT stands for / in the
tests.
"""
import fnmatch
import os
import re
import subprocess
import sys

ROOT = os.environ.get("RAYE_PACKAGES_ROOT", "")
US = "Raye Arch"
OUR_REPOSITORIES = {"core", "extra", "multilib", "raye"}
NVIDIA_DRIVER = "raye-nvidia"
DEPENDENCY = re.compile(r"^([^<>=:]+)(?:(<=|>=|<|>|=)([^:]+))?")


def _sections(path):
    """A file of pacman's database: %NAME% and the lines under it."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
    except OSError:
        return out
    for block in text.split("\n\n"):
        lines = block.strip("\n").split("\n")
        if len(lines[0]) > 2 and lines[0][0] == lines[0][-1] == "%":
            out[lines[0][1:-1]] = lines[1:]
    return out


def split_dependency(text):
    """'qt6-base>=6.8' -> ('qt6-base', '>=', '6.8')"""
    m = DEPENDENCY.match(text.strip())
    return (m[1].strip(), m[2] or "", (m[3] or "").strip()) if m else (text.strip(), "", "")


class Package:
    def __init__(self, folder):
        self.folder = folder
        self.desc = _sections(os.path.join(folder, "desc"))
        self.name = self.first("NAME")
        self.version = self.first("VERSION")
        self._files = None

    def first(self, key):
        return (self.desc.get(key) or [""])[0]

    def dependencies(self):
        return [split_dependency(d) for d in self.desc.get("DEPENDS", [])]

    def provides(self):
        return [split_dependency(d) for d in self.desc.get("PROVIDES", [])]

    def _list(self):
        if self._files is None:
            self._files = _sections(os.path.join(self.folder, "files"))
        return self._files

    def files(self):
        return self._list().get("FILES", [])

    def config_files(self):
        """The files whose changes pacman keeps."""
        return [line.split("\t")[0] for line in self._list().get("BACKUP", [])]


def installed(root=None):
    """name -> Package, for all that is installed"""
    local = (ROOT if root is None else root) + "/var/lib/pacman/local"
    out = {}
    try:
        names = sorted(os.listdir(local))
    except OSError:
        return out
    for name in names:
        package = Package(os.path.join(local, name))
        if package.name:
            out[package.name] = package
    return out


def _meets(have, op, want):
    if not op:
        return True
    if not have:
        return False
    # a version without a release number stands for each of its releases
    if "-" not in want:
        have = have.rsplit("-", 1)[0]
    if have == want:
        return op in ("=", ">=", "<=")
    r = subprocess.run(["/usr/bin/vercmp", have, want], capture_output=True, text=True)
    order = int(r.stdout.strip() or 0)
    return {"=": order == 0, ">=": order >= 0, "<=": order <= 0, ">": order > 0, "<": order < 0}[op]


class Relations:
    def __init__(self, packages):
        self.packages = packages
        self.offers = {}
        for p in packages.values():
            self.offers.setdefault(p.name, []).append((p.name, p.version))
            for name, _, version in p.provides():
                self.offers.setdefault(name, []).append((p.name, version))

    def answering(self, dependency, without=()):
        name, op, version = dependency
        return {p for p, have in self.offers.get(name, ())
                if p not in without and _meets(have, op, version)}

    def needed_by(self, names):
        """These packages and all they need, one after the other."""
        out, todo = {}, [n for n in names if n in self.packages]
        while todo:
            name = todo.pop(0)
            if name in out:
                continue
            needs = set()
            for d in self.packages[name].dependencies():
                needs |= {p for p, _ in self.offers.get(d[0], ())}
            out[name] = sorted(needs - {name})
            todo += out[name]
        return out

    def leaving_with(self, name):
        """What pacman takes along when this package goes: all that needs it."""
        gone, new = [name], {name}
        while new:
            lost, new = new, set()
            for p in self.packages.values():
                if p.name in gone or p.name in new:
                    continue
                for d in p.dependencies():
                    # a need that nothing met before is not broken by this
                    if (any(o in lost for o, _ in self.offers.get(d[0], ()))
                            and lost & self.answering(d)
                            and not self.answering(d, set(gone))):
                        new.add(p.name)
                        break
            gone += sorted(new)
        return gone


def owners(files, packages):
    """file -> the package it is from. The folder may be reached by a link,
    as /bin is; pacman knows the real one."""
    wanted = {}
    for f in files:
        folder, name = os.path.split(f)
        real = os.path.realpath(ROOT + folder)[len(os.path.realpath(ROOT)) if ROOT else 0:]
        for path in (f, os.path.join(real, name)):
            wanted.setdefault(path.lstrip("/"), []).append(f)
    out = {}
    for p in packages.values():
        for path in wanted.keys() & set(p.files()):
            for f in wanted[path]:
                out.setdefault(f, p.name)
        if len(out) == len(set(files)):
            break
    return out


def repository_of(package):
    """The repository that offers this very version."""
    if ROOT:
        return ""
    try:
        r = subprocess.run(["/usr/bin/pacman", "-Si", package.name], capture_output=True, text=True,
                           env={"LC_ALL": "C", "PATH": "/usr/bin"}, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for block in r.stdout.split("\n\n"):
        fields = dict(line.split(" : ", 1) for line in block.splitlines() if " : " in line)
        fields = {k.strip(): v.strip() for k, v in fields.items()}
        if fields.get("Version") == package.version:
            return fields.get("Repository", "")
    return ""


def publisher(package):
    """Raye Arch vouches for its own packages and for those Arch signed, like
    upstream for its own and Ubuntu's. Another repository speaks for itself.
    A package from anywhere else is nobody's."""
    packager = package.first("PACKAGER")
    if packager.startswith(US + " <"):
        return US
    if packager.endswith("@archlinux.org>") and "pgp" in package.desc.get("VALIDATION", []):
        return US
    name = repository_of(package)
    return US if name in OUR_REPOSITORIES else name[:1].upper() + name[1:]


def _relation(d):
    return f"{d[0]} ({d[1]} {d[2]})" if d[1] else d[0]


def _field(package, name):
    if name in ("Package", "binary:Package"):
        return package.name
    if name == "Version":
        return package.version
    if name == "Architecture":
        return package.first("ARCH")
    if name == "Installed-Size":  # KiB
        return str((int(package.first("SIZE") or 0) + 1023) // 1024)
    if name == "Status":
        return "install ok installed"
    if name == "db:Status-Status":
        return "installed"
    if name == "db:Status-Abbrev":
        return "ii "
    if name == "Depends":
        return ", ".join(map(_relation, package.dependencies()))
    if name == "Provides":
        return ", ".join(map(_relation, package.provides()))
    if name == "Maintainer":
        return package.first("PACKAGER")
    return ""


def dpkg_query(args):
    action, form, names = "", "${binary:Package}\t${Version}\n", []
    args = list(args)
    while args:
        a = args.pop(0)
        if a in ("-W", "--show", "-S", "--search", "-L", "--listfiles"):
            action = {"--show": "-W", "--search": "-S", "--listfiles": "-L"}.get(a, a)
        elif a in ("-f", "--showformat") and args:
            form = args.pop(0)
        elif a.startswith("--showformat="):
            form = a.split("=", 1)[1]
        elif a.startswith("-f"):
            form = a[2:].removeprefix("=")
        elif a.startswith("-") and a != "--":
            print(f"dpkg-query: error: unknown option {a}", file=sys.stderr)
            return 2
        elif a != "--":
            names.append(a)
    packages = installed()
    status = 0
    if action == "-S":
        found = owners(names, packages)
        for f in names:
            if f in found:
                print(f"{found[f]}: {f}")
            else:
                print(f"dpkg-query: no path found matching pattern {f}", file=sys.stderr)
                status = 1
        return status
    chosen = []
    for name in names:
        found = [name] if name in packages else fnmatch.filter(packages, name)
        chosen += [packages[p] for p in found if packages[p] not in chosen]
        if not found:
            print(f"dpkg-query: no packages found matching {name}", file=sys.stderr)
            status = 1
    if action == "-L":
        for p in chosen:
            print("\n".join("/" + f.rstrip("/") for f in p.files()))
        return status
    if action == "-W":
        form = form.replace("\\n", "\n").replace("\\t", "\t")
        for p in chosen if names else packages.values():
            sys.stdout.write(re.sub(r"\$\{([^}]*)\}", lambda m: _field(p, m[1]), form))
        return status
    print("dpkg-query: error: need an action option", file=sys.stderr)
    return 2


def apt_cache(args):
    if args[:1] == ["pkgnames"]:
        return 0            # no names of Ubuntu's to choose from
    if not args or args[0] != "depends":
        return 100
    names = [a for a in args[1:] if not a.startswith("-")]
    for name, needs in Relations(installed()).needed_by(names).items():
        print(name)
        for n in needs:
            print(f"  Depends: {n}")
    return 0


def apt_get(args):
    names = [a for a in args if not a.startswith("-")]
    if names[:1] != ["remove"] or not {"-s", "--simulate"} & set(args):
        print("E: only what a removal would do can be asked here", file=sys.stderr)
        return 100
    packages = installed()
    relations = Relations(packages)
    for name in names[1:]:
        if name not in packages:
            print(f"E: Unable to locate package {name}", file=sys.stderr)
            return 100
        for p in relations.leaving_with(name):
            print(f"Remv {p} [{packages[p].version}]")
    return 0


def _ask(*command):
    """What a program prints, "" when it cannot. The tests have a file for it."""
    if ROOT:
        try:
            with open(os.path.join(ROOT, "says", " ".join(command[:2]))) as f:
                return f.read()
        except OSError:
            return ""
    try:
        r = subprocess.run(["/usr/bin/" + command[0], *command[1:]], capture_output=True, text=True,
                           env={"LC_ALL": "C", "PATH": "/usr/bin"}, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout if r.returncode == 0 else ""


def ubuntu_drivers(args):
    """NVIDIA's driver, for the cards it runs: the ones raye-drivers (raye-base)
    installs it for by itself. Its modules are the open ones, which every such
    card takes, so nothing here says which cards take no others ("modalias").
    All other drivers are part of the kernel. Two cards of one kind are named
    once."""
    if args[:1] != ["devices"]:
        return 0            # "list": no driver has packages of modules to choose
    seen = set()
    for block in _ask("lspci", "-Dvmmnn").strip().split("\n\n"):
        card = dict(line.split(":\t", 1) for line in block.splitlines() if ":\t" in line)
        kind, maker, model = (re.match(r"(.*) \[([0-9a-f]{4})\]$", card.get(k, "")) for k in ("Class", "Vendor", "Device"))
        if not (kind and maker and model) or kind[2][:2] != "03" or maker[2] != "10de" \
                or int(model[2], 16) < 0x1e00 or model[2] in seen:
            continue
        if not seen and NVIDIA_DRIVER not in installed() and not _ask("pacman", "-Si", NVIDIA_DRIVER):
            return 0        # no repository of this PC has it
        seen.add(model[2])
        print(f"== {card.get('Slot', '')} ==\nvendor   : {maker[1]}\nmodel    : {model[1]}\n"
              f"driver   : {NVIDIA_DRIVER} - distro non-free recommended\n"
              "driver   : nouveau - distro free builtin")
    return 0


def main(argv):
    called = os.path.basename(argv[0])
    if called == "raye-dpkg-query":
        return dpkg_query(argv[1:])
    if called == "raye-apt-cache":
        return apt_cache(argv[1:])
    if called == "raye-apt-get":
        return apt_get(argv[1:])
    if called == "raye-ubuntu-drivers":
        return ubuntu_drivers(argv[1:])
    if len(argv) == 3 and argv[1] == "publisher":
        packages = installed()
        owner = owners([argv[2]], packages).get(argv[2])
        who = publisher(packages[owner]) if owner else ""
        if who:
            print(who)
        return 0 if who else 1
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
