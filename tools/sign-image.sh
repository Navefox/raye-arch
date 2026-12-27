#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Puts a checksum and a signature next to a finished image, so that whoever
# downloads it can tell that it is whole and ours.
#
#   tools/sign-image.sh <image> <signing key>
#
#   sha256sum -c raye-arch-*.iso.sha256
#   gpg --verify raye-arch-*.iso.sig
set -euo pipefail

image=$(realpath -- "${1:?give the image}")
key=${2:?give the fingerprint of the signing key}
gpg --batch --list-secret-keys "$key" >/dev/null 2>&1 || { echo "no secret key $key here" >&2; exit 1; }

cd "$(dirname "$image")"
name=$(basename "$image")
sha256sum -- "$name" >"$name.sha256"
gpg --batch --yes --local-user "$key" --output "$name.sig" --detach-sign -- "$name"
gpg --batch --verify "$name.sig" "$name" 2>/dev/null || { echo "the signature is not good" >&2; exit 1; }
echo "$name.sha256 and $name.sig are next to the image"
