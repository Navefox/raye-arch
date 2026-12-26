#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Makes the folder a web server hands out so that installed systems get
# Raye's packages with their updates: every package and the list of them,
# signed.
#
#   tools/make-repository.sh <packages folder> <output folder> <signing key>
#
# The key is a fingerprint gpg knows here. It never enters the output or this
# repository, only its public half does, as raye.gpg. What is in the output
# already and did not change is kept, signature and all.
#
# In pacman.conf of an installed system:
#
#   [raye]
#   SigLevel = Required
#   Server = <address of the output folder>
set -euo pipefail

pkgs=${1:?give the folder that holds the packages}
out=${2:?give the output folder}
key=${3:?give the fingerprint of the signing key}
gpg --batch --list-secret-keys "$key" >/dev/null 2>&1 || { echo "no secret key $key here" >&2; exit 1; }
compgen -G "$pkgs/*.pkg.tar.zst" >/dev/null || { echo "no packages in $pkgs" >&2; exit 1; }
mkdir -p "$out"

for f in "$pkgs"/*.pkg.tar.zst; do
  name=${f##*/}
  [[ $name == *-debug-* ]] && continue
  if [[ -e $out/$name ]]; then
    # the same version with other contents would break every PC that has it
    cmp -s "$f" "$out/$name" || { echo "$name changed without a new version" >&2; exit 1; }
  else
    cp -- "$f" "$out/$name"
  fi
  [[ -e $out/$name.sig ]] ||
    gpg --batch --yes --local-user "$key" --output "$out/$name.sig" --detach-sign "$out/$name"
done

# Only the newest version of each package stays, in the list and in the folder.
repo-add --quiet --new --remove --prevent-downgrade --sign --key "$key" "$out/raye.db.tar.zst" "$out"/*.pkg.tar.zst
# A web server and most file hosts know no links.
for f in db files; do
  for end in "" .sig; do
    rm -f "$out/raye.$f$end"
    cp "$out/raye.$f.tar.zst$end" "$out/raye.$f$end"
  done
done
rm -f "$out"/*.old "$out"/*.old.sig
gpg --batch --yes --output "$out/raye.gpg" --export "$key"

bad=0
for f in "$out"/*.sig; do
  gpg --batch --verify "$f" "${f%.sig}" 2>/dev/null || { echo "bad signature: $f" >&2; bad=1; }
done
(( ! bad )) || exit 1
echo "$(find "$out" -name '*.pkg.tar.zst' | wc -l) packages, signed, in $out"
