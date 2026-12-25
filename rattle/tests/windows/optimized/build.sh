#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# build.sh COMPILER LIBDIR OUT LINKER: compiles the standard library and each program of src/ with -O3 for Windows, links them into
# OUT/NAME.exe, and requires of each that no instruction touches memory below `rsp` (check_stack.py), which Windows may overwrite at any
# moment. LIBDIR holds the library's interfaces, built for Windows (see ../build_check.sh).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
compiler=$(realpath "$1"); lib=$(realpath "$2"); out=$(realpath -m "$3"); linker=$(realpath "$4")
library=$here/../../../library
libs=core,os,access,heap,global,alloc,std
crates=(core os access heap global alloc std)
options=(); for name in "${crates[@]}"; do options+=(--interface "$lib/$name.interface" --codegen-interface "$lib/$name.codegen-interface"); done
declare -A below=([core]="" [global]="core" [os]="core" [access]="core os" [heap]="core access os" [alloc]="core global" \
    [std]="core access alloc global heap os")
target=(--target x86_64-windows)
mkdir -p "$out/std"

for crate in "${crates[@]}"; do
  own=(); for name in ${below[$crate]}; do own+=(--interface "$lib/$name.interface" --codegen-interface "$lib/$name.codegen-interface"); done
  "$compiler" bodies --library-crates $libs --crate-name "$crate" --output "$out/std/$crate.bodies" "${target[@]}" "${own[@]}" "$library/$crate/src/lib.rt"
done
for crate in "${crates[@]}"; do
  lower=(); for name in ${below[$crate]}; do lower+=("$out/std/$name.bodies"); done
  "$compiler" object -O3 --library-crates $libs --crate-name "$crate" --output "$out/std/$crate.object" "${target[@]}" "$out/std/$crate.bodies" "${lower[@]}" 2> "$out/notes"
done
for source in "$here"/src/*.rt; do
  name=$(basename "$source" .rt)
  "$compiler" bodies --library-crates $libs --crate-name app --output "$out/$name.bodies" "${target[@]}" "${options[@]}" "$source"
  "$compiler" object -O3 --library-crates $libs --crate-name app --output "$out/$name.object" "${target[@]}" "$out/$name.bodies" "$out"/std/*.bodies 2> "$out/notes"
  "$linker" link --unproved --target x86_64-windows --library-crates $libs --crate-name app --output "$out/$name.exe" "$out/$name.object" "$out"/std/*.object
  python3 -B "$here/../check_stack.py" "$out/$name.exe"
done
