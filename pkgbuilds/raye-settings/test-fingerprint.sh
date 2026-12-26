#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Signing in with a finger, on and off, on a copy of Arch's sign-in rules: the
# password has to work before, between and after.
#
#   test-fingerprint.sh <Settings' data/libexec/fingerprint-signin>
set -euo pipefail

tool=$1
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
export RAYE_PAM_AUTH=$dir/system-auth RAYE_PAM_MODULE=$dir/pam_fprintd.so

fail() { echo "FAILED: $1" >&2; cat "$RAYE_PAM_AUTH" >&2; exit 1; }
run() { sh "$tool" "$@"; }

cat > "$RAYE_PAM_AUTH" <<'END'
#%PAM-1.0

auth       required                    pam_faillock.so      preauth
# Optionally use requisite above if you do not want to prompt for the password
-auth      [success=2 default=ignore]  pam_systemd_home.so
auth       [success=1 default=bad]     pam_unix.so          try_first_pass nullok
auth       [default=die]               pam_faillock.so      authfail
auth       optional                    pam_permit.so

account    required                    pam_unix.so
END
chmod 640 "$RAYE_PAM_AUTH"
cp "$RAYE_PAM_AUTH" "$dir/before"

[[ $(run --check) == off ]] || fail "off at first"
run on 2> /dev/null && fail "on without fprintd"
cmp -s "$RAYE_PAM_AUTH" "$dir/before" || fail "changed without fprintd"

touch "$RAYE_PAM_MODULE"
run on || fail "on"
[[ $(run --check) == on ]] || fail "says on"
[[ $(stat -c %a "$RAYE_PAM_AUTH") == 640 ]] || fail "keeps its rights"
[[ $(grep -A1 preauth "$RAYE_PAM_AUTH" | tail -1) == *sufficient*pam_fprintd.so* ]] || fail "after the locked account"
[[ $(grep -v pam_fprintd "$RAYE_PAM_AUTH") == "$(cat "$dir/before")" ]] || fail "the rest stays"
run on
[[ $(grep -c pam_fprintd "$RAYE_PAM_AUTH") == 1 ]] || fail "only once"
run off || fail "off"
cmp -s "$RAYE_PAM_AUTH" "$dir/before" || fail "as it was"

# rules without the look at locked accounts
grep -v faillock "$dir/before" > "$RAYE_PAM_AUTH"
run on || fail "on without pam_faillock"
[[ $(grep -m1 auth "$RAYE_PAM_AUTH") == *pam_fprintd.so* ]] || fail "first of all"
run off

# rules nobody can sign in with are not written
: > "$RAYE_PAM_AUTH"
run on 2> /dev/null && fail "an empty file"
[[ ! -s $RAYE_PAM_AUTH ]] || fail "leaves an empty file alone"
[[ -z $(find "$dir" -name 'system-auth.*') ]] || fail "leaves nothing behind"
echo "signing in with a finger: ok"
