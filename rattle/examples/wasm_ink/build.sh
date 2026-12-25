#!/bin/bash
# Copyright 2026 AlxcBTW and Claude Code
# SPDX-License-Identifier: Apache-2.0

# build.sh COMPILER OUT: builds `main.rs` as the WebAssembly module OUT/ink.wasm, and copies the page beside it.
# Like tests/wasm/run.sh it needs a COMPILER of exactly these sources, Cargo for antt, and no Bazel. To see the page,
# serve OUT with any static server (a module is not loaded from file://), for example `python3 -m http.server -d OUT`.
set -euo pipefail

compiler=$(realpath "$1")
mkdir -p "$2"
out=$(realpath "$2")
here=$(realpath "$(dirname "$0")")
# The crate, its main file and its exports can be set to build another program (the speed tests do).
name=${NAME:-ink} root=${ROOT:-$here/src/main.rs}
exports=${EXPORTS:-"start=ink::start run=ink::run touch=ink::touch sprinkle=ink::sprinkle pixels=ink::pixels side=ink::side"}
cd "$here/../.."
source bootstrap/steps.sh

writer=compiler/backend/wasm/dev:wasm_dev
writes=$out/writer web=$out/web
mkdir -p "$writes" "$web"

[ -x build/cargo/release/antt ] ||
  build_antt antt --config profile.release.lto=false --config profile.release.codegen-units=16
generate_sources
# An OUT that was used before keeps the program that writes modules and the library, which take most of the time.
if [ ! -x "$writes/wasm_dev" ]; then
  compile "$compiler" "$writes" "$writer"
  link "$compiler" "$writes" wasm_dev
fi

browser=wasm64-unknown-unknown
[ -f "$web/std.bodies" ] || TARGET=$browser compile "$compiler" "$web" library/std bodies

options=()
for below in $(crates library/std); do
  below=$web/$(name "$below")
  options+=(--interface "$below.interface" --codegen-interface "$below.codegen-interface")
done
TARGET=$browser step "$compiler" "$web" "examples/wasm_ink:$name" bodies --edition "$name/2024" --lossy-casts "$name" \
  "${options[@]}" "$root"

bodies=()
for crate in $(TARGET=$browser crates library/std); do bodies+=("$web/$(name "$crate").bodies"); done
"$writes/wasm_dev" "$out/$name.wasm" "$name::every" $(for it in $exports; do echo "${it%%=*}=$name::${it#*::}"; done) \
  -- "${bodies[@]}" "$web/$name.bodies"
[ ! -f "$here/index.html" ] || cp "$here/index.html" "$out/index.html"
ls -l "$out/$name.wasm"
gzip -9 -c "$out/$name.wasm" | wc -c | sed 's/^/gzip bytes: /'
