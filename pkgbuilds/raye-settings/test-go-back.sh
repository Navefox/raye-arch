#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# test-go-back.sh <snapshot-restore>
#
# Goes back to a restore point again and again, and turns the "power" off one
# step later each time. The next start then has to find a whole system: every
# restore point, and the kernel in /boot that belongs to that system.
# Stand-ins play btrfs (a subvolume is a folder with a .subvolume file in it),
# the mounts and mkinitcpio.
set -u

tool=$(realpath "$1")
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT
bin=$work/bin
export top=$work/top root=$work/root
export RAYE_GO_BACK_TOP=$top RAYE_GO_BACK_ROOT=$root
failed=0
mkdir -p "$bin"

stand_in() { cat > "$bin/$1"; chmod +x "$bin/$1"; }

# Every program that changes something counts one step, and the power goes
# before the step called $CUT.
cat > "$work/step" <<'EOF'
n=$(( $(cat "$STEPS") + 1 ))
echo "$n" > "$STEPS"
if [ "$n" = "${CUT:-0}" ]; then kill -9 "$(cat "$STEPS.pid")"; sleep 5; exit 1; fi
EOF
export STEPS=$work/steps STEP=$work/step
for name in mv rm cp rmdir sync; do
  stand_in "$name" <<EOF
#!/bin/bash
. "\$STEP"
[[ $name == mv && \$1 == --exchange && -n \${NO_EXCHANGE:-} ]] && exit 1
[[ $name == sync ]] && exit 0
exec /usr/bin/$name "\$@"
EOF
done
stand_in btrfs <<'EOF'
#!/bin/bash
[[ $2 == list ]] || . "$STEP"
case $2 in
  list)
    cd "$top" && find "${4#"$top"/}" -mindepth 2 -name .subvolume -printf '%h\n' | sort |
      sed 's/^/ID 9 gen 9 top level 5 path /' ;;
  snapshot)
    /usr/bin/cp -a "$3" "$4" ;;
  delete)
    [[ -z $(find "$3" -mindepth 2 -name .subvolume) ]] || exit 1
    /usr/bin/rm -rf -- "${3:?}" ;;
esac
EOF
stand_in findmnt <<'EOF'
#!/bin/bash
case $2 in FSTYPE) echo btrfs ;; FSROOT) echo /@ ;; SOURCE) echo '/dev/x[/@]' ;; esac
EOF
stand_in mountpoint <<< '#!/bin/bash'
stand_in unshare <<'EOF'
#!/bin/bash
# the image says which kernel it was made for
. "$STEP"
while [[ $1 != sh || $2 == -eu ]]; do shift; done
[[ -z ${NO_IMAGE:-} ]] || exit 1
echo "image of $(cat "$2/usr/lib/modules/$3/vmlinuz")" > "$root/boot/initramfs-$4.img.raye-new"
EOF

kernel() { # <system> <text>
  mkdir -p "$1/usr/lib/modules/7-raye"
  echo linux-raye > "$1/usr/lib/modules/7-raye/pkgbase"
  echo "$2" > "$1/usr/lib/modules/7-raye/vmlinuz"
}

computer() { # today's system "new", restore points 1 (same kernel) and 2 (an older one)
  /usr/bin/rm -rf -- "${top:?}" "${root:?}"
  mkdir -p "$top/@/.snapshots/"{1,2}/snapshot "$top/@/var/lib/machines" "$root/"{boot,etc/snapper/configs,proc}
  touch "$top/@/"{,.snapshots/,.snapshots/1/snapshot/,.snapshots/2/snapshot/,var/lib/machines/}.subvolume
  touch "$root/etc/snapper/configs/root"
  echo 'UUID=1 / btrfs subvol=/@ 0 0' > "$root/etc/fstab"
  echo 'root=UUID=1 rootflags=subvol=@' > "$root/proc/cmdline"
  echo today > "$top/@/day"
  kernel "$top/@" new
  for n in 1 2; do
    echo "point $n" > "$top/@/.snapshots/$n/snapshot/day"
    mkdir -p "$top/@/.snapshots/$n/snapshot/"{.snapshots,var/lib/machines}
  done
  kernel "$top/@/.snapshots/1/snapshot" new
  kernel "$top/@/.snapshots/2/snapshot" old
  echo new > "$root/boot/vmlinuz-linux-raye"
  echo 'image of new' > "$root/boot/initramfs-linux-raye.img"
}

run() { # <arguments>: the answer of the program, cut short at step $CUT
  echo 0 > "$STEPS"
  { PATH=$bin:$PATH sh -c 'echo $$ > "$STEPS.pid"; exec sh "$@"' sh "$tool" "$@"; } 2>/dev/null
}

no() { echo "FAILED: $what: $*" >&2; failed=$((failed + 1)); }

whole() { # <day>...: a system that starts, and everything that belongs to it
  local day own
  day=$(cat "$top/@/day" 2>/dev/null)
  [[ " $* " == *" ${day// /-} "* ]] || no "the system is '$day'"
  for n in 1 2; do
    [[ -e $top/@/.snapshots/$n/snapshot/day ]] || no "restore point $n is gone"
  done
  [[ -e $top/@/var/lib/machines/.subvolume ]] || no "a subvolume is gone"
  own=$(cat "$top/@/usr/lib/modules/7-raye/vmlinuz" 2>/dev/null)
  [[ $(cat "$root/boot/vmlinuz-linux-raye") == "$own" ]] || no "/boot has another kernel"
  [[ $(cat "$root/boot/initramfs-linux-raye.img") == "image of $own" ]] || no "/boot has another image"
  [[ -z $(compgen -G "$root/boot/*.raye-new") ]] || no "something is left in /boot"
}

for point in 1 2; do
  what="point $point"
  computer
  [[ $(run go-back $point) == done ]] || no "no 'done'"
  steps=$(cat "$STEPS")
  whole "point-$point"
  [[ $(cat "$top"/@.raye-before-*/day) == today ]] || no "today's system is not kept"
  [[ ! -e $top/@.raye-new ]] || no "the copy is left"
  [[ $(run finish) == done ]] || no "finish has something to do"
  whole "point-$point"

  for ((cut = 1; cut <= steps; cut++)); do
    what="point $point, power off before step $cut of $steps"
    computer
    CUT=$cut run go-back $point > /dev/null
    [[ -e $top/@/day ]] || no "nothing to start"
    # the program that finishes can lose its power as well
    for again in 1 2 3; do CUT=$again run finish > /dev/null; done
    answer=$(run finish)
    [[ $answer == done || $answer == restart ]] || no "finish says '$answer'"
    [[ $(run finish) == done ]] || no "finish does not come to an end"
    whole today "point-$point"
    [[ $(run go-back 2) == done ]] || no "cannot go back after it"
    whole point-2
  done
  echo "point $point: $steps steps, the power cut before each of them"
done

what="without a one-step swap"
computer
[[ $(NO_EXCHANGE=1 run go-back 2) == done ]] || no "no 'done'"
whole point-2

what="no start-up image"
computer
[[ $(NO_IMAGE=1 run go-back 2) == "error failed" ]] || no "no error"
whole today
[[ ! -e $top/@.raye-new ]] || no "the copy is left"

what="a point that is not there"
computer
[[ $(run go-back 7) == "error no-snapshot" ]] || no "no error"
whole today

((failed == 0)) && echo "all passed" || { echo "$failed failed" >&2; exit 1; }
