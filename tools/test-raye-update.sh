#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Tries Raye Update in a throwaway Arch with two small package sources of its
# own: an update in use and one at start-up, a source that is down, an install
# cut by a power loss and its repair, a file in the way, a wrong signature, a pause. Takes
# about 20 seconds and needs no administrator rights, but the clean Arch
# tools/build-packages.sh makes and a copy of upstream's program.
#
#   tools/test-raye-update.sh <raye_update.py of the update repository>
set -euo pipefail

me=$(realpath "$0")
repo=$(dirname "$(dirname "$me")")
base=${RAYE_BUILD:-$HOME/.cache/raye-build}/base

if [[ ${1:-} == --inside ]]; then
  # As root of a namespace of its own.
  upstream=$2 work=$3 root=$3/root
  mkdir -p "$work"/{upper,overlay,root}
  mount -t overlay overlay -o "userxattr,lowerdir=$base,upperdir=$work/upper,workdir=$work/overlay" "$root"
  mount -t proc proc "$root/proc"
  mount --rbind /dev "$root/dev"
  mkdir -p "$root"/{t,fake,run}
  sed '1,/^# ---- the test ----$/d' "$me" > "$root/t/test.sh"
  install -Dm755 "$repo/pkgbuilds/raye-update/raye-update.py" "$root/usr/lib/raye/raye-update"
  install -Dm644 "$upstream" "$root/usr/lib/raye/raye_update.py"
  exec chroot "$root" /usr/bin/env -i PATH=/fake:/usr/bin HOME=/root LANG=C.UTF-8 bash /t/test.sh
fi

upstream=$(realpath "${1:?give raye_update.py of the update repository}")
[[ -x $base/usr/bin/makepkg && -x $base/usr/bin/python ]] ||
  { echo "run tools/build-packages.sh first" >&2; exit 1; }
work=$(mktemp -d "${TMPDIR:-/var/tmp}/raye-update-test.XXXXXX")
trap 'unshare --map-auto --map-root-user -- rm -rf -- "$work"' EXIT
unshare --map-auto --map-root-user --mount --net --pid --fork --kill-child -- \
  bash "$me" --inside "$upstream" "$work"
exit

# ---- the test ----
set -uo pipefail
# Nothing here may reach the PC the test runs on: these only write down
# what they were asked.
for c in systemctl plymouth nmcli fwupdmgr systemd-run journalctl; do printf '#!/bin/sh\necho "%s $*" >> /t/calls\nexit 1\n' $c > /fake/$c; chmod 755 /fake/$c; done
bad=0; ok(){ if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; bad=1; j 's["phase"],s["count"],s["needsRestart"],s["lastInstall"],s["error"],s["brokenSources"]'; pacman -Q demo-app vulkan-demo; tail -4 /t/err* 2>/dev/null; fi; }
# u runs Raye Update, j reads its state
u(){ /usr/lib/raye/raye-update "$@"; }
j(){ python3 -c "import json;s=json.load(open('/var/lib/raye-update/state.json'));print($1)"; }
build(){ # name version extra
  local d=/t/b/$1-$2; mkdir -p $d; chmod 777 $d
  cat > $d/PKGBUILD <<P
pkgname=$1
pkgver=$2
pkgrel=1
arch=(any)
package(){ install -d \$pkgdir/usr/share/$1; echo $2 > \$pkgdir/usr/share/$1/v; head -c 3000000 /dev/urandom > \$pkgdir/usr/share/$1/data; ${3:-:}; }
P
  (cd $d; setpriv --reuid=1000 --regid=1000 --clear-groups env HOME=/home/builder PKGDEST=$d SRCDEST=$d BUILDDIR=$d/w makepkg -f >$d/log 2>&1 || tail -5 $d/log); }
mk(){ # repo name version
  mkdir -p /t/$1; cp /t/b/$2-$3/*.pkg.tar.zst* /t/$1/; repo-add -q /t/$1/$1.db.tar.zst /t/$1/$2-$3-1-any.pkg.tar.zst >/dev/null 2>&1; }
rm -f /etc/makepkg.conf.d/raye.conf; jobs=()
for v in 1 2 3 4; do build demo-app $v & jobs+=($!); done
for v in 1 2 3; do build vulkan-demo $v & jobs+=($!); done
build demo-app 5 'echo x > $pkgdir/usr/share/mine' & jobs+=($!)
wait "${jobs[@]}"
export GNUPGHOME=/t/gpg; mkdir -m700 /t/gpg
gpg --batch --quiet --passphrase '' --quick-gen-key 'Test <test@localhost>' ed25519 sign never 2>/dev/null
for f in /t/b/demo-app-*/*.zst; do gpg --batch --yes --detach-sign $f 2>/dev/null; done
fp=$(gpg --list-keys --with-colons | sed -n 's/^fpr:*\([0-9A-F]*\):/\1/p' | head -1); gpg --export > /t/key.gpg; unset GNUPGHOME
pacman-key --add /t/key.gpg >/dev/null 2>&1; pacman-key --lsign-key $fp >/dev/null 2>&1
# The test has a network of its own, with nothing in it but this server.
python3 -c 'import fcntl, socket, struct
fcntl.ioctl(socket.socket(), 0x8914, struct.pack("16sH14x", b"lo", 1))'
cd /t; python3 -m http.server -b 127.0.0.1 18931 >/dev/null 2>&1 & web=$!
for _ in {1..300}; do (: </dev/tcp/127.0.0.1/18931) 2>/dev/null && break; sleep 0.1; done
cat > /etc/pacman.conf <<P
[options]
Architecture = auto
SigLevel = Optional TrustAll
DownloadUser = alpm
CheckSpace
ParallelDownloads = 5
[one]
SigLevel = PackageRequired
Server = http://127.0.0.1:18931/one
[two]
Server = http://127.0.0.1:18931/two
P
mk one demo-app 1; mk two vulkan-demo 1
pacman -Sy --noconfirm demo-app vulkan-demo >/dev/null 2>&1; pacman -Q demo-app vulkan-demo
ok "nothing to do at first" 'u auto; [[ $(j "s[\"phase\"], s[\"count\"], s[\"checkedEverything\"]") == "idle 0 True" ]]'
sleep 1.1; mk one demo-app 2
u auto; ok "an app update waits, downloaded, no restart" '[[ $(j "s[\"phase\"]=='"'ready'"' and not s[\"needsRestart\"] and s[\"downloadedBytes\"]>0") == True ]]'
ok "the system lists are untouched until the install" 'pacman -Si demo-app | grep -q "Version *: 1-1"'
ok "the install in use was started" 'grep -q "start --no-block raye-update-live@auto" /t/calls'
u install-live now
ok "installed in use" '[[ $(pacman -Q demo-app) == "demo-app 2-1" && $(j "s[\"phase\"], s[\"lastInstall\"][\"ok\"]") == "idle True" ]]'
ok "the downloads are gone" '! ls /var/cache/pacman/pkg/*.zst 2>/dev/null'
sleep 1.1; mk one demo-app 3; mk two vulkan-demo 2
u auto
ok "a driver in the set: all of it waits for a restart" '[[ $(j "s[\"phase\"], s[\"needsRestart\"], s[\"count\"], all(p[\"restart\"] for p in s[\"pending\"])") == "ready True 2 True" ]]'
u install-live now; ok "install now leaves it alone" '[[ $(pacman -Q demo-app) == "demo-app 2-1" ]]'
u arm --then restart; ok "armed" '[[ $(readlink /system-update) == /var/lib/raye-update/offline && $(j "s[\"phase\"]") == armed ]]'
mv /t/one /t/one.off; mv /t/two /t/two.off
u install-offline 2>/t/err; ok "installed at start-up, without any source" '[[ $(pacman -Q demo-app vulkan-demo | tr "\n" " ") == "demo-app 3-1 vulkan-demo 2-1 " && $(j "s[\"phase\"], s[\"lastInstall\"][\"ok\"], s[\"lastInstall\"][\"count\"]") == "idle True 2" && ! -L /system-update ]]'
grep -o 'progress=[0-9]*' /t/calls | tr '\n' ' '; echo
u auto 2>/dev/null; ok "every source gone is an error, not up to date" '[[ $(j "s[\"phase\"], len(s[\"brokenSources\"]), s[\"checkedEverything\"]") == "error 2 False" ]]'; j 's["error"]["code"],s["brokenSources"]'
mv /t/one.off /t/one; sleep 1.1; mk one demo-app 4; u auto 2>/dev/null
ok "one source gone does not stop the other" '[[ $(j "s[\"phase\"], s[\"count\"], len(s[\"brokenSources\"])") == "ready 1 1" ]]'
mv /t/two.off /t/two; sleep 1.1; mk two vulkan-demo 3; u auto
u arm --then restart
# the power goes half way: demo-app is out of the database, its files cut, the lock stays
rm /var/lib/pacman/local/demo-app-3-1/desc; mv /var/lib/pacman/local/demo-app-3-1 /var/lib/pacman/local/demo-app-4-1; : > /usr/share/demo-app/data; : > /var/lib/pacman/db.lck
python3 - <<'P'
import json; f='/var/lib/raye-update/state.json'; s=json.load(open(f)); s['phase']='installing'; s['installAttempts']=1; json.dump(s,open(f,'w'))
P
ok "a cut install is seen, by anyone" 'u cut-short && touch -d "1 hour ago" /var/lib/pacman/db.lck && setpriv --reuid=1000 --regid=1000 --clear-groups /usr/lib/raye/raye-update cut-short'
u install-offline 2>/t/err2; ok "a cut install is finished at the next start" '[[ $(pacman -Q demo-app vulkan-demo 2>&1 | tr "\n" " ") == "demo-app 4-1 vulkan-demo 3-1 " && -s /usr/share/demo-app/data && ! -e /var/lib/pacman/db.lck ]] && pacman -Qkq demo-app'
tail -3 /t/err2
ok "nothing is cut short any more" '! u cut-short'
rm /var/lib/pacman/local/demo-app-4-1/desc; : > /usr/share/demo-app/data; mv /t/one /t/one.off
ok "no repair without its source, and it is not forgotten" '! u repair 2>/t/err4 && ! pacman -Q demo-app 2>/dev/null && u cut-short'
mv /t/one.off /t/one
ok "repaired once the source is back" 'u repair 2>/t/err4 && ! u cut-short && [[ $(pacman -Q demo-app) == "demo-app 4-1" && -s /usr/share/demo-app/data ]]'
sleep 1.1; mk one demo-app 5; echo mine > /usr/share/mine; before=$(stat -c %Y /var/lib/pacman/sync/one.db)
u auto; u install-live now 2>/t/err3
ok "a file in the way: nothing changed, said so" '[[ $(pacman -Q demo-app) == "demo-app 4-1" && $(j "s[\"lastInstall\"][\"ok\"], s[\"count\"], s[\"needsRestart\"]") == "False 1 True" && $(cat /usr/share/mine) == mine ]]'
ok "the system lists are given back" '[[ $(stat -c %Y /var/lib/pacman/sync/one.db) == $before ]] && pacman -Si demo-app | grep -q "Version *: 4-1"'
rm /usr/share/mine; u auto; u arm --then restart; u install-offline 2>/dev/null; ok "installed once the file is gone" '[[ $(pacman -Q demo-app) == "demo-app 5-1" ]]'
rm -f /run/reboot-required* /run/raye-update/startup-install-done; python3 -c "import runpy; m=runpy.run_path('/usr/lib/raye/raye-update', run_name='t'); m['up'].ask_for_restart(m['up'].installed_since_boot())"; ok "a restart is asked for the driver only" '[[ $(cat /run/reboot-required.pkgs) == vulkan-demo ]]'
( exec 7>/var/lib/pacman/db.lck; sleep 3 ) & sleep 0.3; u check 2>/dev/null; ok "another install at work: wait" '[[ $(j "s[\"phase\"], s[\"waitReason\"]") == "waiting busy" ]]'; sleep 3; rm -f /var/lib/pacman/db.lck
u pause 2; u auto; ok "a pause" '[[ $(j "s[\"phase\"]") == paused ]]'; u resume
mk one demo-app 4; sleep 1.1
python3 - <<'P'
import shutil; shutil.copy('/t/b/demo-app-2/demo-app-2-1-any.pkg.tar.zst.sig','/t/one/demo-app-5-1-any.pkg.tar.zst.sig')
P
pacman -Rdd --noconfirm demo-app >/dev/null 2>&1; pacman -U --noconfirm /t/b/demo-app-1/*.zst >/dev/null 2>&1
repo-add -q /t/one/one.db.tar.zst /t/one/demo-app-5-1-any.pkg.tar.zst >/dev/null 2>&1; rm -rf /var/cache/pacman/pkg/*
u auto 2>/dev/null; ok "a signature that does not fit is refused" '[[ $(j "s[\"phase\"]") == error && $(pacman -Q demo-app) == "demo-app 1-1" ]]'; j 's["error"]["code"]'
ok "nothing calls apt" '! grep -rq "apt\|dpkg" /t/calls /t/err*'
kill $web; exit $bad
