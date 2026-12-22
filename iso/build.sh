#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds the Raye Arch live image.
#
#   sudo iso/build.sh <folder with the Raye Arch packages> [output folder]
#
# The packages are the *.pkg.tar.zst files made from pkgbuilds/. They are
# not signed yet, so this is for test images only.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
pkgs=${1:?give the folder that holds the Raye Arch packages}
out=${2:-$PWD/out}
(( EUID == 0 )) || { echo "run this as root" >&2; exit 1; }
command -v mkarchiso >/dev/null || { echo "install archiso first" >&2; exit 1; }
compgen -G "$pkgs/*.pkg.tar.zst" >/dev/null || { echo "no packages in $pkgs" >&2; exit 1; }

work=$(mktemp -d "${TMPDIR:-/var/tmp}/raye-iso.XXXXXX")
trap 'rm -rf "$work"' EXIT

# A repository pacman can read, made from the package files.
mkdir "$work/repo"
for f in "$pkgs"/*.pkg.tar.zst; do
  [[ $f == *-debug-* ]] || cp -- "$f" "$work/repo/"
done
repo-add -q "$work/repo/raye.db.tar.zst" "$work/repo"/*.pkg.tar.zst

cp -a "$here" "$work/profile"
rm -f "$work/profile/build.sh"
cat >> "$work/profile/pacman.conf" <<EOF

[raye]
SigLevel = Optional TrustAll
Server = file://$work/repo
EOF

# The services the live system starts.
wants=$work/profile/airootfs/etc/systemd/system
mkdir -p "$wants/multi-user.target.wants"
ln -sf /usr/lib/systemd/system/sddm.service "$wants/display-manager.service"
ln -sf /usr/lib/systemd/system/NetworkManager.service "$wants/multi-user.target.wants/NetworkManager.service"
ln -sf /usr/lib/systemd/system/bluetooth.service "$wants/multi-user.target.wants/bluetooth.service"
ln -sf /etc/systemd/system/raye-live-user.service "$wants/multi-user.target.wants/raye-live-user.service"

# Nothing may stop the start to ask questions on a text screen.
ln -sf /dev/null "$wants/systemd-firstboot.service"
ln -sf /usr/share/zoneinfo/UTC "$work/profile/airootfs/etc/localtime"
printf 'KEYMAP=us\n' > "$work/profile/airootfs/etc/vconsole.conf"

mkarchiso -v -w "$work/build" -o "$out" "$work/profile"
