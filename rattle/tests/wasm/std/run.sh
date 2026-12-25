#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# run.sh COMPILER OUT: has `build_wasm` write a module of src/lib.rs and checks in Node.js what `std` and `cfg` do there,
# and in Wasmtime too if `wasmtime` is on the PATH. It needs Node.js, and Cargo for antt. COMPILER has to be of exactly
# these sources. Exits 1 if a check fails.
set -euo pipefail

compiler=$(realpath "$1")
mkdir -p "$2"
out=$(realpath "$2")
cd "$(dirname "$0")/../../.."
source bootstrap/steps.sh
web=wasm64-unknown-unknown

[ -x build/cargo/release/antt ] ||
  build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
generate_sources

echo "The program that builds a module of a library"
build_wasm=$out/build_wasm
mkdir -p "$build_wasm"
compile "$compiler" "$build_wasm" compiler/cli/build_wasm
link "$compiler" "$build_wasm" build_wasm

words=() libraries=()
for below in $(TARGET=$web crates library/std); do
  word=$(name "$below")=$(TARGET=$web root "$below")
  for dependency in $(TARGET=$web dependencies "$below"); do word+=,$(name "$dependency"); done
  words+=("$word")
  libraries+=("$(name "$below")")
done
all=$(IFS=,; echo "${libraries[*]}")
"$build_wasm/build_wasm" build --unproved --target $web --crate-name std_cases --output "$out/std_cases.wasm" \
  --library-crates "$all" "${words[@]}" "std_cases=tests/wasm/std/src/lib.rs,$all"

timeout 300 node tests/wasm/std/check.mjs "$out/std_cases.wasm"

if command -v wasmtime > /dev/null; then
  failed=0 cases=0
  while read -r name wanted; do
    cases=$((cases + 1))
    if got=$(timeout 60 wasmtime run -W memory64=y --invoke "$name" "$out/std_cases.wasm" 2> "$out/wasmtime.txt"); then
      got=$((got & 0xffffffff))
    elif grep -q 'wasm trap' "$out/wasmtime.txt"; then
      got=stops
    else
      got="no answer: $(tail -1 "$out/wasmtime.txt")"
    fi
    [ "$got" = "$wanted" ] || { echo "error: wasmtime: $name: $got, and not $wanted" && failed=1; }
  done < <(node tests/wasm/std/check.mjs --list)
  [ "$failed" = 0 ]
  echo "$cases cases in wasmtime: ok"
fi
