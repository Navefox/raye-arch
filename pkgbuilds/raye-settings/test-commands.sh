#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# raye-settings-commands in a throwaway folder: put, put again, a new KDE, a
# KDE that is gone, and the way back; then what the commands open.
#
#   test-commands.sh <raye-settings-commands> <folder with Raye's commands>
set -euo pipefail
tool=$(realpath "$1") raye=$(realpath "$2")
r=$(mktemp -d)
trap 'rm -rf "$r"' EXIT
export RAYE_STOCK_ROOT=$r
fail() { echo "FAILED: $*" >&2; exit 1; }
bin=$r/usr/bin apps=$r/usr/share/applications share=$r/usr/share/raye-settings
mkdir -p "$bin" "$apps" "$share/wrappers"
cp "$raye"/{systemsettings,kcmshell6} "$share/wrappers/"
kde() { # version
  local c
  for c in systemsettings kcmshell6; do printf '\177ELF %s %s' "$c" "$1" > "$bin/$c"; done
  chmod 755 "$bin"/{systemsettings,kcmshell6}
  echo "Name=System Settings $1" > "$apps/systemsettings.desktop"
}
check() { # what, version
  local c
  for c in systemsettings kcmshell6; do
    cmp -s "$raye/$c" "$bin/$c" || fail "$1: $c is not Raye's"
    [[ -x $bin/$c && -x $bin/$c.kde ]] || fail "$1: $c does not start"
    grep -qa "$c $2" "$bin/$c.kde" || fail "$1: KDE's $c is not kept"
  done
  [[ ! -e $apps/systemsettings.desktop ]] || fail "$1: KDE's entry is still in the menu"
  grep -q "$2" "$share/kde/systemsettings.desktop" || fail "$1: KDE's entry is not kept"
}
"$tool" put; [[ -z $(ls "$bin") ]] || fail "commands appeared without KDE's"
kde 1; ln -s systemsettings "$bin/kinfocenter"
"$tool" put; check first 1
"$tool" put; check again 1
kde 2; "$tool" put; check "new KDE" 2

# what they open
printf '#!/bin/sh\ncase $1 in --knows) [ "$2" = kcm_known ];; *) echo "raye $*";; esac\n' > "$bin/raye-settings"
printf '#!/bin/sh\necho "kde $*"\n' | tee "$bin/kcmshell6.kde" > "$bin/systemsettings.kde"
chmod 755 "$bin/raye-settings"
opens() { # expected, command, arguments
  local want=$1 got
  shift
  got=$(PATH=$bin:$PATH RAYE_SETTINGS_SYSTEMSETTINGS_REAL=$bin/systemsettings.kde \
        RAYE_SETTINGS_KCMSHELL_REAL=$bin/kcmshell6.kde "$bin/$1" "${@:2}" | sed 's/ *$//')
  [[ $got == "$want" ]] || fail "$* opens '$got', not '$want'"
}
opens "raye" systemsettings
opens "raye --page kcm_known" systemsettings kcm_known
opens "kde kcm_other" systemsettings kcm_other
opens "raye --page kcm_known" kcmshell6 kcm_known
opens "kde kcm_other" kcmshell6 kcm_other
opens "raye --page system/about" kinfocenter

kde 3; "$tool" put; "$tool" back
for c in systemsettings kcmshell6; do grep -qa "$c 3" "$bin/$c" || fail "back: $c is not KDE's"; done
grep -q 3 "$apps/systemsettings.desktop" || fail "back: KDE's entry is not in the menu"
[[ -z $(find "$r" -name '*.kde' -o -name '*.raye-new' -o -name kde) ]] || fail "back: leftovers"
kde 4; "$tool" put; rm "$bin"/{systemsettings,kcmshell6}; "$tool" put
[[ -z $(find "$r" -name '*.kde' -o -path '*kde/*') ]] || fail "leftovers of a KDE that is gone"
echo "raye-settings-commands: ok"
