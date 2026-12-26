#!/bin/bash
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
source "$here/../../bootstrap/modules.sh"
unset room
export JOB_MEMORY=4

record_call() {
  [[ $# == 1 ]] || return 2
  printf '%s\n' "$1" > "seen-${room:-alone}"
  [[ ! ${room:-} ]]
}
export -f record_call

item='  a "quoted" name and \ path  '
JOBS=4 each record_call <<< "$item"
for attempt in 4GiB 8GiB alone; do
  cmp "seen-$attempt" <(printf '%s\n' "$item")
done

rm seen-alone
JOBS=1 each record_call < /dev/null
[[ ! -e seen-alone ]]
printf '%s\n' '17 42 my_crate' | JOBS=1 each record_call
cmp seen-alone <(printf '%s\n' '17 42 my_crate')

fail_call() { return 1; }
export -f fail_call
if JOBS=2 each fail_call <<< batch; then
  echo 'error: dispatch accepted a failed final attempt' >&2
  exit 1
fi

# A parallel run that is killed leaves no line to try again, so `each` has to fail at once.
kill_run() { [[ ! ${room:-} ]] || kill -KILL "$PPID"; }
export -f kill_run
if JOBS=2 each kill_run <<< batch 2> /dev/null; then
  echo 'error: dispatch lost a line whose run was killed' >&2
  exit 1
fi

# Stop a valid manifest at the first build step, without requiring AnTT or any mounts.
mkdir -p reference/{stage0,mounts}
cp "$here/stage0.sh" reference/stage0/
printf '#!/bin/bash\nexit 42\n' > reference/mounts/generate.sh
chmod +x reference/mounts/generate.sh
unset SKIPPED UNCOMPILED
check_manifest() {
  local status=0
  printf '%s' "$2" > crates
  bash reference/stage0/stage0.sh --unproved crates program > stage0.log 2>&1 || status=$?
  [[ $status == "$1" ]] || { cat stage0.log >&2; echo "error: unexpected manifest status $status" >&2; exit 1; }
}
check_manifest 42 $'core core/lib.rt\n_Example9 app/main.rt core'
check_manifest 2 $'core core/lib.rt\nbad.name app/main.rt core'
grep -q '^error: invalid crate name' stage0.log
check_manifest 2 $'core core/lib.rt\napp app/main.rt bad.name'
grep -q '^error: invalid crate name' stage0.log
echo 'check-dispatch-test: ok'
