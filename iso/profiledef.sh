#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# shellcheck disable=SC2034

# The Raye Arch live image: it starts the Raye desktop from a USB stick
# without touching the disk. Written for this project from the mkarchiso
# profile documentation.

iso_name="raye-arch"
iso_label="RAYE_ARCH"
iso_publisher="Raye Linux <https://github.com/Raye-Linux>"
iso_application="Raye Arch live image"
iso_version="$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y.%m.%d)"
install_dir="raye"
buildmodes=('iso')
# UEFI only for now. Secure Boot has to be off: nothing here is signed yet.
bootmodes=('uefi.systemd-boot')
arch="x86_64"
pacman_conf="pacman.conf"
airootfs_image_type="squashfs"
airootfs_image_tool_options=('-comp' 'zstd' '-Xcompression-level' '15' '-b' '1M')
file_permissions=(
  ["/etc/sudoers.d/raye-live"]="0:0:440"
  ["/usr/lib/raye-live/make-live-user"]="0:0:755"
)
