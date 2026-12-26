#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds the packages in pkgbuilds/, each in a clean Arch of its own, so a
# recipe that forgets a dependency fails here. No administrator rights needed.
#
#   tools/build-packages.sh                     what has not been built yet
#   tools/build-packages.sh raye-apps ...       these, and what they still need
#   tools/build-packages.sh -f raye-apps        again, although it is there
#
# Finished packages go to $RAYE_BUILD/packages, together with a repository
# ("raye") made from them; the log of each one goes to $RAYE_BUILD/logs.
#
#   RAYE_BUILD   where everything is kept   (default ~/.cache/raye-build)
#   RAYE_WORK    where the building happens (default $RAYE_BUILD/work)
#   RAYE_JOBS    how many packages at the same time (default 3)
#
# Needs an Arch system with pacman and user namespaces, and a range for the
# user in /etc/subuid and /etc/subgid, which useradd sets up by itself.
set -euo pipefail

me=$(realpath "$0")
repo=$(dirname "$(dirname "$me")")
export RAYE_BUILD=${RAYE_BUILD:-$HOME/.cache/raye-build}
export RAYE_WORK=${RAYE_WORK:-$RAYE_BUILD/work}
base=$RAYE_BUILD/base
out=$RAYE_BUILD/packages

say() { printf '%(%H:%M:%S)T  %s\n' -1 "$*"; }

# Everything below "inside" runs as root of a namespace of its own, which is
# this user and nobody else outside of it.
inside() {
  unshare --map-auto --map-root-user --mount --pid --fork --kill-child -- \
    /bin/bash "$me" --inside "$@"
}

# The few parts of the running system a build may see.
mounts() { # root
  mount -t proc proc "$1/proc"
  mount --rbind /sys "$1/sys"
  mount -t tmpfs -o mode=755 dev "$1/dev"
  local d
  for d in null zero full random urandom tty; do
    : > "$1/dev/$d"
    mount --bind "/dev/$d" "$1/dev/$d"
  done
  ln -s /proc/self/fd "$1/dev/fd"
  ln -s fd/0 "$1/dev/stdin"
  ln -s fd/1 "$1/dev/stdout"
  ln -s fd/2 "$1/dev/stderr"
  mkdir "$1/dev/shm" "$1/dev/pts"
  mount -t tmpfs -o mode=1777 shm "$1/dev/shm"
  mount -t devpts -o newinstance,ptmxmode=0666 devpts "$1/dev/pts"
  ln -s pts/ptmx "$1/dev/ptmx"
  mount -t tmpfs -o mode=1777,size=16g tmp "$1/tmp"
}

make_base() {
  local new=$base.new
  rm -rf "$new"
  mkdir -p "$new"/{proc,sys,dev,run,tmp,etc/pacman.d,var/lib/pacman,var/cache/pacman/pkg}
  chmod 1777 "$new/tmp"
  cp -L /etc/pacman.d/mirrorlist "$new/etc/pacman.d/mirrorlist"
  cat > "$new/etc/pacman.conf.raye" <<'CONF'
[options]
Architecture = auto
SigLevel = Required DatabaseOptional
LocalFileSigLevel = Optional
ParallelDownloads = 5

[core]
Include = /etc/pacman.d/mirrorlist

[extra]
Include = /etc/pacman.d/mirrorlist
CONF
  mounts "$new"
  pacman-key --gpgdir "$new/etc/pacman.d/gnupg" --init
  pacman-key --gpgdir "$new/etc/pacman.d/gnupg" --populate archlinux
  pacman -Sy --noconfirm --root "$new" --config "$new/etc/pacman.conf.raye" \
    --gpgdir "$new/etc/pacman.d/gnupg" --cachedir "$RAYE_BUILD/cache" base-devel
  mv "$new/etc/pacman.conf.raye" "$new/etc/pacman.conf"
  cat >> "$new/etc/pacman.conf" <<'CONF'

[raye]
SigLevel = Optional TrustAll
Server = file:///packages
CONF
  mkdir -p "$new/etc/makepkg.conf.d"
  cat > "$new/etc/makepkg.conf.d/raye.conf" <<'CONF'
OPTIONS+=('!debug')
PKGDEST=/build/out
SRCDEST=/sources
BUILDDIR=/build/work
PACKAGER="${PACKAGER:-Raye Arch <https://github.com/Raye-Linux/raye-arch>}"
MAKEFLAGS="-j$(nproc)"
CONF
  chroot "$new" useradd --uid 1000 --create-home builder
  umount -l "$new/proc" "$new/sys" "$new/dev" "$new/tmp"
  rm -rf "$base"
  mv "$new" "$base"
}

make_package() { # name
  local name=$1 dir=$RAYE_WORK/$1 root deps
  rm -rf "$dir"
  mkdir -p "$dir"/{upper,overlay,root,build} "$RAYE_BUILD"/{cache,sources,packages}
  root=$dir/root
  mount -t overlay overlay -o "userxattr,lowerdir=$base,upperdir=$dir/upper,workdir=$dir/overlay" "$root"
  mounts "$root"
  mkdir -p "$root"/{packages,sources,build}
  # Not in the overlay: there, files and folders can seem to be on different
  # disks, which programs that move files notice.
  mount --bind "$dir/build" "$root/build"
  mkdir -p "$root"/build/{out,work,recipe}
  mount --bind "$RAYE_BUILD/packages" "$root/packages"
  mount --bind "$RAYE_BUILD/sources" "$root/sources"
  mount --bind "$RAYE_BUILD/cache" "$root/var/cache/pacman/pkg"
  cp -L /etc/resolv.conf "$root/etc/resolv.conf"
  cp -a "$repo/pkgbuilds/$name/." "$root/build/recipe/"
  chown -R 1000:1000 "$root/build"
  chown 1000:1000 "$root/sources"

  # What the recipe says it needs, and nothing else. When a part of that wants
  # JACK it comes from PipeWire, as in the image: pacman alone would pick jack2.
  # shellcheck disable=SC2016
  mapfile -t deps < <(chroot --userspec=1000:1000 "$root" /bin/bash -c '
    cd /build/recipe; CARCH=x86_64; source ./PKGBUILD
    printf "%s\n" "${depends[@]}" "${makedepends[@]}" "${checkdepends[@]}"' | sed '/^$/d' | sort -u)
  # One at a time: they share the downloads and the repository.
  exec 9> "$RAYE_BUILD/.lock"
  flock 9
  chroot "$root" pacman -Sy
  if grep -q jack <<< "$(chroot "$root" pacman -Sp --noconfirm --needed "${deps[@]}" 2>&1)"; then
    chroot "$root" pacman -S --noconfirm --needed --asdeps pipewire-jack
  fi
  chroot "$root" pacman -Syu --noconfirm --needed --asdeps "${deps[@]}"
  flock -u 9

  # The keys the sources are signed with, kept next to the recipe.
  local key
  for key in "$root"/build/recipe/keys/pgp/*.asc; do
    [[ -e $key ]] || continue
    chroot --userspec=1000:1000 "$root" /usr/bin/env HOME=/home/builder \
      gpg --batch --import "/build/recipe/keys/pgp/${key##*/}"
  done

  chroot --userspec=1000:1000 "$root" /usr/bin/env -i PATH=/usr/bin HOME=/home/builder \
    LANG=C.UTF-8 TERM=dumb USER=builder LOGNAME=builder ${PACKAGER:+PACKAGER="$PACKAGER"} \
    /bin/bash -lc 'cd /build/recipe && exec makepkg --noconfirm --noprogressbar'

  flock 9
  local f
  for f in "$root"/build/out/*.pkg.tar.zst; do
    install -m644 -o 0 -g 0 "$f" "$RAYE_BUILD/packages/"
  done
}

if [[ ${1:-} == --inside ]]; then
  shift
  "$@"
  exit
fi

(( EUID != 0 )) || { echo "run this as a normal user" >&2; exit 1; }
force=
[[ ${1:-} == -f ]] && { force=1; shift; }

version_of() { # package folder: read each time, a recipe may change meanwhile
  local info=$repo/pkgbuilds/$1/.SRCINFO
  echo "$(sed -n 's/^\tpkgver = //p;T;q' "$info")-$(sed -n 's/^\tpkgrel = //p;T;q' "$info")"
}

# Who makes what, and who needs whom, from the .SRCINFO files.
declare -A maker needs version
for info in "$repo"/pkgbuilds/*/.SRCINFO; do
  p=$(basename "$(dirname "$info")")
  while IFS= read -r n; do maker[$n]=$p; done < <(sed -n 's/^pkgname = //p' "$info")
  version[$p]=$(version_of "$p")
done
for p in "${!version[@]}"; do
  while IFS= read -r d; do
    m=${maker[${d%%[<>=]*}]:-}
    [[ -n $m && $m != "$p" ]] && needs[$p]+=" $m"
  done < <(sed -nE 's/^\t(make|check)?depends = //p' "$repo/pkgbuilds/$p/.SRCINFO" | sort -u)
done

built() { # package folder: true when all its packages are there in this version
  local n
  while IFS= read -r n; do
    compgen -G "$out/$n-${version[$1]}-*.pkg.tar.zst" >/dev/null || return 1
  done < <(sed -n 's/^pkgname = //p' "$repo/pkgbuilds/$1/.SRCINFO")
}

declare -A seen=() asked=()
queue=()
plan() { # package folder
  [[ -z ${seen[$1]:-} ]] || return 0
  seen[$1]=1
  local d
  for d in ${needs[$1]:-}; do plan "$d"; done
  if [[ -n $force && -n ${asked[$1]:-} ]] || ! built "$1"; then queue+=("$1"); fi
}
if (( $# )); then
  for p in "$@"; do
    [[ -n ${version[$p]:-} ]] || { echo "no recipe called $p" >&2; exit 1; }
  done
else
  mapfile -t < <(printf '%s\n' "${!version[@]}" | sort)
  set -- "${MAPFILE[@]}"
fi
for p in "$@"; do asked[$p]=1; done
for p in "$@"; do plan "$p"; done
(( ${#queue[@]} )) || { say "nothing to build"; exit 0; }
say "to build: ${queue[*]}"

mkdir -p "$out" "$RAYE_WORK" "$RAYE_BUILD"/{logs,cache,sources}
index() {
  rm -f "$out"/raye.{db,files}*
  if compgen -G "$out/*.pkg.tar.zst" >/dev/null; then
    repo-add -q "$out/raye.db.tar.zst" "$out"/*.pkg.tar.zst >/dev/null
  else
    tar -c --zstd -f "$out/raye.db.tar.zst" -T /dev/null
    ln -s raye.db.tar.zst "$out/raye.db"
  fi
}

if [[ ! -x $base/usr/bin/makepkg ]]; then
  say "making the clean Arch"
  inside make_base > "$RAYE_BUILD/logs/base.log" 2>&1 ||
    { say "FAILED, see $RAYE_BUILD/logs/base.log"; exit 1; }
fi

finish() { # package folder: drops older versions of it and lists the new one
  local n f r now
  now=$(version_of "$1")
  while IFS= read -r n; do
    for f in "$out/$n"-*.pkg.tar.zst; do
      r=${f##*/"$n"-}
      [[ $r =~ ^[^-]+-[^-]+-[^-]+\.pkg\.tar\.zst$ && $f != "$out/$n-$now"-* ]] && rm -f "$f"
    done
  done < <(sed -n 's/^pkgname = //p' "$repo/pkgbuilds/$1/.SRCINFO")
  index
}
locked() { ( flock 9; "$@" ) 9> "$RAYE_BUILD/.lock"; }

# state: waiting, running, done or failed
declare -A state=() job=()
for p in "${queue[@]}"; do state[$p]=waiting; done
bad=0 running=0
locked index
while :; do
  left=0
  for p in "${queue[@]}"; do
    [[ ${state[$p]} == waiting ]] || continue
    left=1
    ready=1
    for d in ${needs[$p]:-}; do
      case ${state[$d]:-done} in
        done) ;;
        failed) say "skipped  $p, it needs $d"; state[$p]=failed; bad=1; continue 2 ;;
        *) ready= ;;
      esac
    done
    [[ -n $ready ]] && (( running < ${RAYE_JOBS:-3} )) || continue
    say "building $p $(version_of "$p")"
    inside make_package "$p" > "$RAYE_BUILD/logs/$p.log" 2>&1 &
    job[$!]=$p
    state[$p]=running
    running=$((running + 1))
  done
  if (( ! running )); then
    (( left )) && continue
    break
  fi
  pid=
  if wait -n -p pid; then ok=1; else ok=; fi
  p=${job[$pid]}
  running=$((running - 1))
  if [[ -n $ok ]]; then
    locked finish "$p"
    state[$p]=done
    say "built    $p"
  else
    state[$p]=failed
    bad=1
    say "FAILED   $p, see $RAYE_BUILD/logs/$p.log"
  fi
  unshare --map-auto --map-root-user -- rm -rf "$RAYE_WORK/$p"
done
exit "$bad"
