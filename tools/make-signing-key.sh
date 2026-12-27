#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Makes the key that signs Raye Arch's packages. Needed once, by the person who
# keeps it. gpg asks for a password for the key.
#
#   tools/make-signing-key.sh [backup folder]
#
# The key has two halves. The secret one stays in gpg on this PC and, locked
# with its password, in the backup folder (default ~/raye-arch-key), which
# belongs on a USB stick in a drawer. The public one goes into
# pkgbuilds/raye-keyring, and with it onto every Raye Arch PC.
#
# Running it again makes no second key. It writes both halves again.
set -euo pipefail

name='Raye Arch packages'
backup=${1:-$HOME/raye-arch-key}
recipe=$(cd "$(dirname "$0")/../pkgbuilds/raye-keyring" && pwd)
command -v gpg >/dev/null || { echo "gpg is missing" >&2; exit 1; }
if tty=$(tty 2>/dev/null); then export GPG_TTY=$tty; fi

fingerprint() {
  { gpg --batch --with-colons --list-secret-keys "=$name" 2>/dev/null || true; } |
    awk -F: '$1 == "fpr" && !seen++ { print $10 }'
}

key=$(fingerprint)
if [[ -z $key ]]; then
  echo "Choose a password for the key. Without it nobody can sign, you included."
  # The first part only vouches for the second, which does the signing and can
  # be replaced without a new key on every PC.
  gpg --batch --quiet --quick-generate-key "$name" ed25519 cert never
  key=$(fingerprint)
  [[ -n $key ]] || { echo "no key was made" >&2; exit 1; }
fi
if ! gpg --batch --with-colons --list-secret-keys "$key" | awk -F: '$1 == "ssb" && $12 ~ /s/ && $2 !~ /[re]/ { ok = 1 } END { exit !ok }'; then
  gpg --batch --quiet --quick-add-key "$key" ed25519 sign 3y
fi

(
  umask 077
  mkdir -p "$backup"
  gpg --batch --quiet --yes --armor --output "$backup/secret-key.asc" --export-secret-keys "$key"
  revoke=${GNUPGHOME:-$HOME/.gnupg}/openpgp-revocs.d/$key.rev
  [[ ! -e $revoke ]] || cp -- "$revoke" "$backup/revoke.asc"
)

# The recipe of raye-keyring knows the file by its sum, and a new key is a new
# version of it.
old=$(sha256sum "$recipe/raye.gpg" 2>/dev/null | cut -d' ' -f1 || true)
gpg --batch --quiet --yes --output "$recipe/raye.gpg" --export "$key"
new=$(sha256sum "$recipe/raye.gpg" | cut -d' ' -f1)
if [[ $new != "$old" ]] || ! grep -q "$new" "$recipe/PKGBUILD" "$recipe/.SRCINFO"; then
  day=$(date +%Y%m%d)
  sed -i -E "s/^pkgver=.*/pkgver=$day/; s/^(sha256sums=\(')[^']*/\1$new/" "$recipe/PKGBUILD"
  sed -i -E "s/^(\tpkgver = ).*/\1$day/; 0,/^\tsha256sums = /s/^(\tsha256sums = ).*/\1$new/" "$recipe/.SRCINFO"
fi

# What was just made can sign, and the public half is enough to tell.
check=$(mktemp -d)
trap 'gpgconf --homedir "$check" --kill all 2>/dev/null || true; rm -rf -- "$check"' EXIT
echo test >"$check/file"
gpg --batch --quiet --yes --local-user "$key" --detach-sign "$check/file"
gpg --homedir "$check" --batch --quiet --import "$recipe/raye.gpg"
gpg --homedir "$check" --batch --quiet --trust-model always --verify "$check/file.sig" "$check/file" 2>/dev/null ||
  { echo "the key does not work" >&2; exit 1; }

echo
echo "Done. The key is $key"
echo "Copy the folder $backup to a USB stick and keep the stick safe."
