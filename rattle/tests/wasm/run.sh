#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# run.sh COMPILER OUT: builds this crate as a WebAssembly module and as a native program, and has check.mjs compare
# them. It also has `build_wasm` write a module of a library, calls its exports, and checks what it refuses. It needs Node.js, and Cargo for antt, but no Bazel. COMPILER has to be of exactly these sources, since the
# program that writes the module reads its files. Exits 1 if a check fails.
set -euo pipefail

compiler=$(realpath "$1")
mkdir -p "$2"
out=$(realpath "$2")
cd "$(dirname "$0")/../.."
source bootstrap/steps.sh

exports=()
for it in count run stops read copy; do exports+=("$it=wasm_cases::$it"); done
writer=compiler/backend/wasm/dev:wasm_dev
writes=$out/writer native=$out/native web=$out/web
mkdir -p "$writes" "$native" "$web"

echo "The sources that are generated"
[ -x build/cargo/release/antt ] ||
  build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
generate_sources

echo "The program that writes modules"
compile "$compiler" "$writes" "$writer"
link "$compiler" "$writes" wasm_dev

echo "The program that builds a module of a library"
build_wasm=$out/build_wasm
mkdir -p "$build_wasm"
compile "$compiler" "$build_wasm" compiler/cli/build_wasm
link "$compiler" "$build_wasm" build_wasm

echo "The crate and the library, each native and for WebAssembly"
browser=wasm32-unknown-unknown
compile "$compiler" "$native" library/std
TARGET=$browser compile "$compiler" "$web" library/std bodies

# crate FOLDER NAME ROOT KIND [OPTION...]: compiles the crate with this main file, with the library in FOLDER.
crate() {
  local folder=$1 name=$2 root=$3 kind=$4 below options=()
  for below in $(crates library/std); do
    below=$folder/$(name "$below")
    options+=(--interface "$below.interface" --codegen-interface "$below.codegen-interface")
  done
  step "$compiler" "$folder" "tests/wasm:$name" "$kind" "${@:5}" --edition "$name/2024" --lossy-casts "$name" \
    "${options[@]}" "$root"
}
crate "$native" wasm_cases tests/wasm/src/main.rs object --baseline
link "$compiler" "$native" wasm_cases
"$native/wasm_cases" > "$out/expected.txt"
TARGET=$browser crate "$web" wasm_cases tests/wasm/src/main.rs bodies
TARGET=$browser crate "$web" wasm_refused tests/wasm/refused/src/main.rs bodies

bodies=()
for crate in $(TARGET=$browser crates library/std); do bodies+=("$web/$(name "$crate").bodies"); done

# module OUT CRATE EXPORT...: writes the module of this crate.
module() {
  local file=$1 name=$2
  shift 2
  "$writes/wasm_dev" "$file" "$name::every" "$@" -- "${bodies[@]}" "$web/$name.bodies"
}

# refuses EXPECTED CRATE EXPORT...: the module isn't written, and the messages have every line of the file EXPECTED.
refuses() {
  local expected=$1 line failed=0
  shift
  rm -f "$out/refused.wasm"
  if module "$out/refused.wasm" "$@" 2> "$out/messages.txt"; then
    echo "error: a module was written that has to be refused: $*" && return 1
  fi
  [ ! -e "$out/refused.wasm" ] || { echo "error: a refused module was left behind: $*" && return 1; }
  while IFS= read -r line; do
    grep -qF -- "$line" "$out/messages.txt" || { echo "error: no message has: $line" && failed=1; }
  done < "$expected"
  [ "$failed" = 0 ] || { cat "$out/messages.txt" && return 1; }
}

echo "Exports that are refused"
refused=()
for it in opens_a_file reads_the_time starts_a_thread exits rounds_once calls_c takes_a_pointer takes_128_bits \
  takes_a_wrapper takes_text gives_a_pair is_generic; do
  refused+=("$it=wasm_refused::$it")
done
refuses tests/wasm/refused/expected.txt wasm_refused "${refused[@]}"
refuses <(echo "the module has two exports with the name \`run\`") wasm_cases "${exports[@]}" run=wasm_cases::count
refuses <(echo "the module has two exports with the name \`memory\`") wasm_cases memory=wasm_cases::count
refuses <(echo "the function of the export \`none\` is missing") wasm_cases none=wasm_cases::none

echo "The module"
module "$out/wasm_cases.wasm" wasm_cases "${exports[@]}"

# A wrong module may run forever.
timeout 300 node tests/wasm/check.mjs "$out/wasm_cases.wasm" "$out/expected.txt"

echo "A library that build_wasm builds"
# The library's crates, as words of `build`, from source.
words=() libraries=()
for below in $(TARGET=$browser crates library/std); do
  word=$(name "$below")=$(TARGET=$browser root "$below")
  for dependency in $(TARGET=$browser dependencies "$below"); do word+=,$(name "$dependency"); done
  words+=("$word")
  libraries+=("$(name "$below")")
done
all=$(IFS=,; echo "${libraries[*]}")

# builds OUTPUT NAME ROOT [WORD...]: a module of the crate NAME, over the library.
builds() {
  local file=$1 name=$2 root=$3
  "$build_wasm/build_wasm" build --unproved --target $browser --crate-name "$name" --output "$file" \
    --library-crates "$all" "${words[@]}" "${@:4}" "$name=$root,$all"
}

builds "$out/exports.wasm" exports tests/wasm/exports/src/lib.rs
timeout 300 node tests/wasm/exports.mjs "$out/exports.wasm"

echo "A library that calls its host, and Hello World under WASI"
builds "$out/imports.wasm" imports tests/wasm/imports/src/lib.rs
timeout 300 node tests/wasm/imports.mjs "$out/imports.wasm" > "$out/imports.txt"
diff <(printf 'Hello, world!\nimports: ok\n') "$out/imports.txt"
cat "$out/imports.txt"

# not_built MESSAGE NAME SOURCE: the source can't be a module, the message says why, and no file is left.
not_built() {
  echo "$3" > "$out/$2.rs"
  rm -f "$out/$2.wasm"
  if builds "$out/$2.wasm" "$2" "$out/$2.rs" 2> "$out/messages.txt"; then
    echo "error: $2 was built, and has to be refused" && return 1
  fi
  [ ! -e "$out/$2.wasm" ] || { echo "error: a refused module was left behind: $2" && return 1; }
  grep -qF -- "$1" "$out/messages.txt" || { echo "error: $2 has no message: $1" && cat "$out/messages.txt" && return 1; }
}

export='#[unsafe(no_mangle)] pub extern "C" fn'
not_built 'exports nothing' nothing 'pub fn f() -> u32 { 1 }'
not_built 'has a `main`' program "$export f() -> u32 { 1 } fn main() {}"
not_built "a module without imports can't call the system" opens "$export f() -> u32 { std::fs::File::open(\"a\").is_ok() as u32 }"
not_built 'a module has only one thread' threads "$export f() -> u32 { std::thread::spawn(|| 1).join().unwrap_or(0) }"
not_built 'an import that takes or gives something else than a number' slices \
  "unsafe extern \"C\" { fn h(bytes: &[u8]); } $export f() -> u32 { unsafe { h(b\"a\") }; 1 }"
echo "build_wasm: ok"
