#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# planted_proof.sh [BAZEL ...]: plants bugs in copies of the crate `pe_hash`, and requires that its proof refuses each.
# planted.sh builds with `--unproved`, so it tries the tests and never the proof. The arguments are the command that runs
# Bazel (`bazel` if there are none). A bug is caught only if antt's error names the text that is named here: a build that
# fails for another reason is no catch, so the unchanged crate has to pass first. No source file of the checkout is changed:
# Bazel takes the copy's package before the checkout's (`--package_path`). But it runs in the checkout, so its outputs there
# are those of the last copy until the next build. Exit 0 only if all are caught.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
workspace=$(cd "$here/../../../.." && pwd)
package=compiler/backend/pe/pe_hash
[ $# -gt 0 ] || set -- bazel
# Bazel drops a folder of `--package_path` that it doesn't find, so the path is made absolute (TMPDIR can be relative).
work=$(mktemp -d) && [ -d "$work" ] && work=$(realpath "$work") || { echo "FAIL  mktemp made no folder" >&2; exit 1; }
trap 'rm -rf "$work"' EXIT

# name | exact text in src/lib.rt | replacement | what antt's error must name
bugs=(
  "length-as-u32|(bytes.len() as u64)|(bytes.len() as u32 as u64)|goal cast-len"
  "own-bytes-as-ones|copy_from_slice(&[0; 32]);|copy_from_slice(&[1; 32]);|zero_bytes 32"
)

# prove NAME: the report of `pe_hash_test` with the copy NAME.
prove() {
  (cd "$workspace" && "${bazel[@]}" test --curses=no --test_output=errors --package_path="$work/$1:%workspace%" "//$package:pe_hash_test" 2>&1)
}
# copy NAME: a failure ends the script, since Bazel takes the checkout's package if the copy has no BUILD.bazel.
copy() {
  mkdir -p "$work/$1/$package" && cp -r "$workspace/$package/." "$work/$1/$package/" || { echo "FAIL  $1: the crate could not be copied" >&2; exit 1; }
}

bazel=("$@")
copy unchanged
report=$(prove unchanged) || { echo "FAIL  unchanged: its proof has to pass, or no refusal means anything; got:"; sed 's/^/        /' <<< "$report"; exit 1; }
echo "ok      unchanged: proved"

caught=0
for bug in "${bugs[@]}"; do
  IFS='|' read -r name from to wanted <<< "$bug"
  copy "$name"
  python3 -I - "$work/$name/$package/src/lib.rt" "$from" "$to" <<'PY' || { echo "FAIL  $name: python3 didn't run, or the text to replace is not in src/lib.rt exactly once"; continue; }
import sys
path, old, new = sys.argv[1:]
text = open(path, encoding="utf-8").read()
if text.count(old) != 1: sys.exit(1)
open(path, "w", encoding="utf-8", newline="\n").write(text.replace(old, new))
PY
  report=$(prove "$name"); status=$?
  error=$(sed -n "/^error: /,/^found [0-9]* error/p" <<< "$report")
  if [ $status != 0 ] && [[ $error == *"$wanted"* ]]; then
    echo "caught  $name: $(head -1 <<< "$error")"
    caught=$((caught + 1))
  else
    echo "MISSED  $name (status $status); antt's error has to name [$wanted]; got:"; sed 's/^/        /' <<< "$report"
  fi
done
echo "$caught of ${#bugs[@]} planted bugs refused by the proof"
[ $caught = ${#bugs[@]} ]
