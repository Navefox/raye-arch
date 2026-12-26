#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# raye-stock-files on a copy of the installed Plasma's files: put, put again,
# a new Raye, a new Plasma, a Plasma that asks for more, and the way back.
#
#   test-stock-files.sh <raye-stock-files> <osd folder> <lockscreen folder> [root of Plasma]
set -euo pipefail
tool=$(realpath "$1") osd=$(realpath "$2") lock=$(realpath "$3") plasma=${4:-}
q=usr/lib/qt6/qml/org/kde/plasma/workspace/osd
l=usr/share/plasma/shells/org.kde.plasma.desktop/contents/lockscreen
r=$(mktemp -d) s=$(mktemp -d)
trap 'rm -rf "$r" "$s"' EXIT
export RAYE_STOCK_ROOT=$r
for f in $q/{qmldir,Osd.qml,OsdItem.qml} $l/{LockScreen.qml,config.xml}; do
  if [[ -e $plasma/$f.plasma ]]; then install -Dm644 "$plasma/$f.plasma" "$s/$f"
  else install -Dm644 "$plasma/$f" "$s/$f"; fi
done
mkdir -p "$r"/usr/share/raye/shell/{osd,lockscreen}
cp "$osd"/{qmldir,Osd.qml,OsdItem.qml} "$r/usr/share/raye/shell/osd/"
cp "$lock"/{LockScreen.qml,config.xml} "$r/usr/share/raye/shell/lockscreen/"
new_plasma() { cp -r "$s/usr" "$r/"; }
raye_in() { cmp -s "$r/usr/share/raye/shell/osd/$1" "$r/$q/$1" || cmp -s "$r/usr/share/raye/shell/lockscreen/$1" "$r/$l/$1"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
all_in() { for f in qmldir Osd.qml OsdItem.qml LockScreen.qml config.xml; do raye_in "$f" || fail "$1: $f is not Raye's"; done; }
kept() { for f in $(cd "$s" && find usr -type f); do cmp -s "$s/$f" "$r/$f.plasma" || fail "$1: Plasma's ${f##*/} is not kept"; done; }

"$tool" put; [[ ! -e $r/$q/qmldir ]] || fail "files appeared without Plasma"
new_plasma; "$tool" put; all_in first; kept first
"$tool" put; all_in again; kept again
echo '// new' >> "$r/usr/share/raye/shell/lockscreen/LockScreen.qml"
"$tool" put; all_in "new Raye"; kept "new Raye"
echo '// new' >> "$s/$l/LockScreen.qml"; echo '# new' >> "$s/$q/qmldir"
new_plasma; "$tool" put; all_in "new Plasma"; kept "new Plasma"
cp "$s/$l/LockScreen.qml" "$s/keep"; echo '    signal somethingNew()' >> "$s/$l/LockScreen.qml"
new_plasma; "$tool" put 2>/dev/null
cmp -s "$s/$l/LockScreen.qml" "$r/$l/LockScreen.qml" || fail "Plasma's lock screen has to stay when Raye's does not fit"
[[ ! -e $r/$l/LockScreen.qml.plasma ]] || fail "a leftover copy of Plasma's lock screen"
raye_in Osd.qml || fail "the volume display goes on alone"
mv "$s/keep" "$s/$l/LockScreen.qml"; new_plasma; "$tool" put; all_in "fits again"; kept "fits again"
"$tool" back
for f in $(cd "$s" && find usr -type f); do cmp -s "$s/$f" "$r/$f" || fail "back: ${f##*/} is not Plasma's"; done
[[ -z $(find "$r" -name '*.plasma' -o -name '*.raye-new') ]] || fail "back: leftovers"
echo "raye-stock-files: ok"
