#!/usr/bin/env bash
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
#
# check.sh PACKAGE [NAME]...: check.ps1 for Linux. Builds each named program of src/ with the unpacked Linux
# package and with rustc (RUSTC), runs both and compares what they print. Without names, the programs that run on
# every system. It writes only into a new folder, which it names at the end. The exit code is 0 if no line differs.
set -u
[ $# -ge 1 ] && [ -x "$1/rattle" ] || { echo "usage: check.sh PACKAGE [NAME]..." >&2; exit 2; }
package=$(cd "$1" && pwd); shift
src=$(cd "$(dirname "$0")" && pwd)/src
[ $# -ge 1 ] || set -- fmt strs slices colls nums floats iters net files sync time threads_time
work=$(mktemp -d)
libraries=core,os,access,heap,global,alloc,std
built=()
for library in ${libraries//,/ }; do built+=("$library=$package/std/$library.rti"); done
code=0
for name in "$@"; do
  # (not `build.sh`: it takes only `.rt` files, which the compiler reads by Rattle's stricter rules)
  "$package/rattle" build --unproved --crate-name "$name" --output "$work/$name-rattle" --library-crates "$libraries" \
    "${built[@]}" "$name=$src/$name.rs,core,std" > "$work/$name.log" 2>&1 ||
    { cat "$work/$name.log"; echo "$name: Rattle did not build it"; code=2; continue; }
  "${RUSTC:-rustc}" --edition 2024 -A warnings -o "$work/$name-rust" "$src/$name.rs" ||
    { echo "$name: rustc did not build it"; code=2; continue; }
  for who in rust rattle; do
    mkdir -p "$work/$who/$name"
    (cd "$work/$who/$name" && timeout 300 "$work/$name-$who" > "$work/$name-$who.txt" 2> "$work/$name-$who.err")
    echo "exit code $?" >> "$work/$name-$who.txt"
  done
  if cmp -s "$work/$name-rust.txt" "$work/$name-rattle.txt"; then
    echo "$name: $(wc -l < "$work/$name-rust.txt") lines as Rust's"
  else
    echo "$name: differs (< Rust, > Rattle)"
    diff "$work/$name-rust.txt" "$work/$name-rattle.txt" | head -20 | cut -c1-200
    [ $code -ne 0 ] || code=1
  fi
done
echo "written to $work"
exit $code
