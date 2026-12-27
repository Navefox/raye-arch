#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Uploads the folder tools/make-repository.sh made to the "packages" release of
# this repository on GitHub, where installed systems get their updates from
# (pkgbuilds/raye-keyring/raye-mirrorlist).
#
#   tools/publish-packages.sh <repository folder>          says what it would do
#   tools/publish-packages.sh <repository folder> --go     does it
#
# The packages go up before the list that names them, and old ones are deleted
# last. A PC that updates meanwhile finds everything its list names.
set -euo pipefail

dir=${1:?give the folder tools/make-repository.sh made}
go=${2:-}
project=${RAYE_PROJECT:-Raye-Linux/raye-arch}
tag=packages
[[ -s $dir/raye.db && -s $dir/raye.db.sig ]] || { echo "no signed raye.db in $dir" >&2; exit 1; }

# Everything has a signature that the public key in the recipe agrees with.
here=$(cd "$(dirname "$0")/.." && pwd)
check=$(mktemp -d)
trap 'gpgconf --homedir "$check" --kill all 2>/dev/null || true; rm -rf -- "$check"' EXIT
gpg --homedir "$check" --batch --quiet --import "$here/pkgbuilds/raye-keyring/raye.gpg"
for f in "$dir"/*.pkg.tar.zst "$dir/raye.db" "$dir/raye.files"; do
  gpg --homedir "$check" --batch --trust-model always --verify "$f.sig" "$f" 2>/dev/null ||
    { echo "not signed with the key in raye-keyring: ${f##*/}" >&2; exit 1; }
  # GitHub would change such a name, and pacman would not find the file.
  [[ ${f##*/} =~ ^[A-Za-z0-9._+-]+$ ]] || { echo "GitHub does not keep this name: ${f##*/}" >&2; exit 1; }
  (( $(stat -c %s "$f") < 2147483648 )) || { echo "too big for GitHub: ${f##*/}" >&2; exit 1; }
done

there=$check/there
gh release view "$tag" --repo "$project" --json assets --jq '.assets[].name' >"$there" 2>/dev/null || : >"$there"
mapfile -t new < <(cd "$dir" && printf '%s\n' *.pkg.tar.zst *.pkg.tar.zst.sig | sort | comm -23 - <(sort "$there"))
mapfile -t old < <(cd "$dir" && printf '%s\n' *.pkg.tar.zst *.pkg.tar.zst.sig | sort |
  comm -13 - <(grep -E '\.pkg\.tar\.zst(\.sig)?$' "$there" | sort))

printf 'upload  %s\n' "${new[@]}"
echo "renew   raye.db raye.files, with their signatures"
printf 'delete  %s\n' "${old[@]}"
if [[ $go != --go ]]; then
  echo "Nothing was changed. Add --go to do it."
  exit 0
fi

gh release view "$tag" --repo "$project" >/dev/null 2>&1 ||
  gh release create "$tag" --repo "$project" --prerelease --title "Packages" \
    --notes "The signed packages Raye Arch PCs get with their updates. Nothing to download by hand."
cd "$dir"
(( ! ${#new[@]} )) || gh release upload "$tag" --repo "$project" "${new[@]}"
gh release upload "$tag" --repo "$project" --clobber raye.files.sig raye.files raye.db.sig raye.db
for f in "${old[@]}"; do gh release delete-asset "$tag" "$f" --repo "$project" --yes; done
echo "Published."
