#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# package.sh COMPILER OUT: a compiler folder with which `cargo rattle build --target wasm64-unknown-unknown` writes
# modules: `rattle`, `build_wasm`, the standard library in `std/` and, built for WebAssembly, in
# `std/wasm64-unknown-unknown/`. It is for trying the target out; it is not a release package, and nothing in it has a
# proof. COMPILER has to be of exactly these sources. It needs Cargo for antt, but no Bazel.
set -euo pipefail

compiler=$(realpath "$1")
[ ! -e "$2" ] || { echo "error: $2 exists" >&2; exit 1; }
mkdir -p "$2"
out=$(realpath "$2")
cd "$(dirname "$0")/../.."
source bootstrap/steps.sh

[ -x build/cargo/release/antt ] ||
  build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
generate_sources

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/writer" "$work/native" "$work/web" "$out/std/wasm64-unknown-unknown"

compile "$compiler" "$work/writer" compiler/cli/build_wasm
link "$compiler" "$work/writer" build_wasm
cp "$compiler" "$out/rattle"
cp "$work/writer/build_wasm" "$out/build_wasm"

# keep FROM TO: a library's three files, under the names that a package has.
keep() {
  local crate
  for crate in $(crates library/std); do
    crate=$(name "$crate")
    cp "$1/$crate.interface" "$2/$crate.rti"
    cp "$1/$crate.codegen-interface" "$2/$crate.rtc"
    cp "$1/$crate.bodies" "$2/$crate.rtb"
  done
}

compile "$compiler" "$work/native" library/std bodies
keep "$work/native" "$out/std"
TARGET=wasm64-unknown-unknown compile "$compiler" "$work/web" library/std bodies
TARGET=wasm64-unknown-unknown keep "$work/web" "$out/std/wasm64-unknown-unknown"
echo "package: $out"
