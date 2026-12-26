#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# The clean-up of pacman's downloads and the look for an install that was cut
# short, in a folder that stands for /.
#   test-package-files.sh FOLDER-OF-THE-HELPERS
set -euo pipefail

helpers=$(realpath "$1")
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
ok() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; exit 1; fi; }

cache=$root/var/cache/pacman/pkg
db=$root/var/lib/pacman
mkdir -p "$cache/download-abc" "$db"
printf '%4096s' > "$cache/one-1.0-1-x86_64.pkg.tar.zst"
touch "$cache/one-1.0-1-x86_64.pkg.tar.zst.sig" "$cache/note"
printf '%4096s' > "$cache/download-abc/two-1.0-1-x86_64.pkg.tar.zst.part"

clean() { sh "$helpers/storage-clean" "$@" --root "$root" apt; }
ok "says what can go, and leaves it" \
  '[[ $(clean | cut -f 1,2,4) == "size	apt	3" && -e $cache/one-1.0-1-x86_64.pkg.tar.zst ]]'
touch "$db/db.lck"
ok "nothing goes while pacman works" \
  '[[ $(clean --apply | grep error) == "error	apt	busy" && -e $cache/one-1.0-1-x86_64.pkg.tar.zst ]]'
rm "$db/db.lck"
ok "the downloads go, other files stay" \
  '[[ $(clean --apply | cut -f 1,2,4) == "freed	apt	3" && $(cd "$cache" && find . -type f) == ./note ]]'

look() {
  RAYE_TROUBLESHOOT_TEST=1 RAYE_TROUBLESHOOT_ROOT=$root sh "$helpers/troubleshoot" check update 2>/dev/null |
    grep '^check update-packages'
}
ok "no lock, no problem" '[[ $(look) == *ok ]]'
touch "$db/db.lck"
ok "a fresh lock is an install at work" '[[ $(look) == *ok ]]'
touch -d '1 hour ago' "$db/db.lck"
ok "an old lock is an install that was cut short" '[[ $(look) == *"problem repair-updates"* ]]'
