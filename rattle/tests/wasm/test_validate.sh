#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# test_validate.sh MODULE: a known good module and a copy with a one-byte change in its version.
set -euo pipefail
validate=$(dirname "$0")/validate.sh
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

must_fail() {
  if bash "$validate" "$1" > "$tmp/log" 2>&1; then
    echo "error: validation should have failed for $1" >&2
    exit 1
  fi
  grep -qF "$2" "$tmp/log" || { cat "$tmp/log" >&2; exit 1; }
}

# The two directories differ only by the last newline. Checking the wrong one would miss the bad module.
good=$tmp/modules
bad=$good$'\n'
mkdir -p "$good/sub folder" "$bad"
must_fail "$bad" 'no .wasm files'
cp -- "$1" "$good/sub folder/ok.wasm"
bash "$validate" "$good"
cp -- "$1" "$bad/bad.wasm"
printf '\002' | dd of="$bad/bad.wasm" bs=1 seek=4 conv=notrunc 2> "$tmp/dd" || { cat "$tmp/dd" >&2; exit 1; }
must_fail "$bad" 'invalid module:'
echo 'Empty directory and single-byte corruption rejected: ok'
