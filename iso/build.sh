#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds the Raye Arch live image. No administrator rights needed.
#
#   iso/build.sh <folder with the Raye Arch packages> [output folder]
#
# The packages are the *.pkg.tar.zst files tools/build-packages.sh makes.
# They are taken as they are, so use only what you built yourself. For an image
# others get, sign it afterwards with tools/sign-image.sh. The work needs about
# 20 GB in $TMPDIR (default /var/tmp).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
pkgs=${1:?give the folder that holds the Raye Arch packages}
out=${2:-$PWD/out}
command -v mkarchiso >/dev/null || { echo "install archiso first" >&2; exit 1; }
compgen -G "$pkgs/*.pkg.tar.zst" >/dev/null || { echo "no packages in $pkgs" >&2; exit 1; }

work=$(mktemp -d "${TMPDIR:-/var/tmp}/raye-iso.XXXXXX")
# Parts of the work folder belong to the users of the image, which only the
# root of this user's own namespace can remove.
as_root() {
  if (( EUID == 0 )); then "$@"
  else unshare --map-auto --map-root-user -- "$@"; fi
}
trap 'as_root rm -rf -- "$work"' EXIT

# A repository pacman can read, made from the package files.
mkdir "$work/repo"
for f in "$pkgs"/*.pkg.tar.zst; do
  [[ $f == *-debug-* ]] || cp -- "$f" "$work/repo/"
done
repo-add -q --prevent-downgrade "$work/repo/raye.db.tar.zst" "$work/repo"/*.pkg.tar.zst

cp -a "$here" "$work/profile"
rm -f "$work/profile/build.sh"
# In front of Arch's own repositories: some packages, such as plasma-workspace,
# are Arch's with Raye's changes and have the same name.
sed -i "/^\[core\]/i [raye]\nSigLevel = Optional TrustAll\nServer = file://$work/repo\n" \
  "$work/profile/pacman.conf"

# Drivers, as files: Raye Setup installs them on a PC with a card they are for
# (raye-target), also without a network. The Wi-Fi ones need nothing else.
stick=$work/profile/airootfs/usr/share/raye/stick
mkdir -p "$stick/wifi"
cp -- "$work/repo"/linux-raye-broadcom-wl-*.pkg.tar.zst "$stick/wifi/"

# With NVIDIA's goes everything that it needs and the image does not have.
if compgen -G "$work/repo/raye-nvidia-*" >/dev/null; then
  mkdir -p "$work/lists" "$stick/graphics"
  ask() { as_root pacman --noconfirm --config "$work/profile/pacman.conf" --dbpath "$work/lists" "$@"; }
  names() { ask -Sp --print-format %n "$@" | grep -xE '[a-z0-9@._+-]+' | sort; }
  mapfile -t image < <(grep -vE '^[[:space:]]*(#|$)' "$here/packages.x86_64")
  ask -Sy
  names "${image[@]}" >"$work/image"
  names "${image[@]}" raye-nvidia | comm -13 "$work/image" - >"$work/driver"
  grep -qx raye-nvidia "$work/driver"
  echo "The driver on the stick:" $(<"$work/driver")
  ask -Swdd --noprogressbar --cachedir "$stick/graphics" - <"$work/driver"
fi

# What the live system starts. The other services come from the list in
# raye-base (50-raye.preset), which systemd reads at the first start.
wants=$work/profile/airootfs/etc/systemd/system
mkdir -p "$wants/multi-user.target.wants"
ln -sf /usr/lib/systemd/system/sddm.service "$wants/display-manager.service"
ln -sf /etc/systemd/system/raye-live-user.service "$wants/multi-user.target.wants/raye-live-user.service"

# Nothing may stop the start to ask questions on a text screen.
ln -sf /dev/null "$wants/systemd-firstboot.service"
ln -sf /usr/share/zoneinfo/UTC "$work/profile/airootfs/etc/localtime"
printf 'KEYMAP=us\n' > "$work/profile/airootfs/etc/vconsole.conf"

# The boot loader of the stick leaves the screen to the firmware. mkarchiso would
# give it GRUB's own drivers for the cards of some virtual machines too. Those
# change the picture without the firmware knowing, and "Safe graphics" is then
# nothing but stripes.
mkdir "$work/bin"
printf '#!/bin/bash\nexec %q "${@/all_video/efi_gop}"\n' "$(command -v grub-mkstandalone)" \
  >"$work/bin/grub-mkstandalone"
chmod +x "$work/bin/grub-mkstandalone"

# Raye Setup shows how far it is, and asks for enough room, by the size the
# system has when it is unpacked. It is known when the system gets packed.
# So is the list of fonts: every file of the image has the same date, so
# fontconfig takes the list it made halfway through the packages for the
# last word, and most fonts would be missing, Raye's own too.
printf '#!/bin/bash\nset -e\nif [[ -d $1/usr/lib/raye-live ]]; then\n  chroot "$1" /usr/bin/fc-cache -rs\n  du -sx --block-size=1 "$1" | cut -f1 >"$1/usr/lib/raye-live/unpacked-size"\nfi\nexec %q "$@"\n' \
  "$(command -v mksquashfs)" >"$work/bin/mksquashfs"
chmod +x "$work/bin/mksquashfs"

PATH=$work/bin:$PATH mkarchiso -v -w "$work/build" -o "$out" "$work/profile"
