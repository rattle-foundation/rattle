#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

# The provider-backed test launcher hands in real runfile paths for the same
# library interfaces, contracts and checked logic as the package fixture.
work=$(mktemp -d "$1/many_functions.XXXXXXXX")
rattle=$2
generator=$3
logic=(--logic-hashes "$4" --checked-logic "$5")
interfaces=(--interface "$6" --interface "$7")
codegen=(--codegen-interface "$8" --codegen-interface "$9")
tuning=${10}
shift 10
library_crates=core,os,access,global,alloc,heap,std
contracts=()
for crate in core os access global alloc heap std; do
  [[ "$1" == */"$crate.contracts" ]]
  contracts+=(--contracts "$1")
  shift
done
[[ "$1" == -- ]]
shift
while (($#)); do
  [[ "$1" == --logic && "$2" == *=* ]]
  logic+=("$1" "$2")
  shift 2
done

package="$work/package"
python3 -B "$generator" "$package"
(
  cd "$package"
  sha256sum --strict --check - <<'HASHES'
152a74bb11898b7a9c0b9f405fa1143eb44593eb63c19c162b051552a3e106da  Rattle.json
24e82b583806c68ea74ac941ecfc520565b0177c4fa8bf7edc2d8073eaa7659f  proofs/Lib.antt
fa7bca90cbfa193543658dee2b5b8d0a9344ee61b1ccc3b52a59f0777297ebbd  src/lib.rt
HASHES
)
source="$package/src/lib.rt"
tactic=(--antt "Lib.antt=$package/proofs/Lib.antt")
out="$work/manyfunctions"
budget=50000000

run() {
  local step=$1
  shift
  env -i GLIBC_TUNABLES="$tuning" "$rattle" "$step" --crate-name manyfunctions "$@"
}
checked() {
  local label=$1
  shift
  if ! run "$@" >"$work/$label.stdout" 2>"$work/$label.stderr" ||
     grep -Fq 'this build checks no proof' "$work/$label.stdout" "$work/$label.stderr"; then
    cat "$work/$label.stdout" "$work/$label.stderr" >&2
    return 1
  fi
}
contract_args=(
  --threads 2 --library-crates "$library_crates"
  "${interfaces[@]}" "${logic[@]}" "${contracts[@]}" --untracked
)

# A refusal has its own output so it cannot seed the positive proof.
status=0
run contracts "${contract_args[@]}" --step-limit 1 --output "$work/refused.contracts" "$source" \
  >"$work/refused.stdout" 2>"$work/refused.stderr" || status=$?
if ((status != 1)) || ! grep -qi 'step limit' "$work/refused.stderr" ||
   grep -qi 'compiler bug' "$work/refused.stderr" || [[ -e "$work/refused.contracts" ]]; then
  echo 'expected AnTT to refuse the one-step budget' >&2
  cat "$work/refused.stdout" "$work/refused.stderr" >&2
  exit 1
fi

checked interface interface --threads 1 --output "$out.rti" "${interfaces[@]}" \
  "${codegen[@]}" --codegen-output "$out.rtc" "$source"
test -s "$out.rti"
test -s "$out.rtc"

checked tests-theorem theorem --tests --threads 2 --output "$out.tests.theorem" \
  "${interfaces[@]}" "${logic[@]}" "${contracts[@]}" "${tactic[@]}" --untracked --step-limit "$budget" "$source"
# With no test functions, the theorem command must write an empty marker.
test -f "$out.tests.theorem"
test ! -s "$out.tests.theorem"

checked contracts contracts "${contract_args[@]}" --step-limit "$budget" --output "$out.contracts" "$source"
test -s "$out.contracts"

# A library's theorem needs the promise that its typing step follows, which it does below.
checked theorem theorem --then-typing --threads 2 --output "$out.theorem" "${interfaces[@]}" \
  "${logic[@]}" "${contracts[@]}" --contracts "$out.contracts" "${tactic[@]}" --untracked --step-limit "$budget" "$source"
test -s "$out.theorem"

checked typing typing --threads 2 --output "$out.typing" \
  "${logic[@]}" "${contracts[@]}" --step-limit "$budget" "$out.theorem"
test -s "$out.typing"
