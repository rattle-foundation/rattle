#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# An optimized build gives the same bytes with 1 thread and with 16, from two folders, and from the same files twice.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/src/lib.rt")
mkdir -p "$1"
cd "$1"

# Many instances of a few generic functions, at types that are made in different orders.
{
  echo '#[derive(Drop)]'
  echo 'pub struct Pair<A, B>(pub A, pub B);'
  echo 'pub fn id<T>(x: T) -> T { x }'
  echo 'pub fn swap<A, B>(p: Pair<A, B>) -> Pair<B, A> { Pair(p.1, p.0) }'
  for i in $(seq 1 60); do
    echo "pub fn f$i<T>(x: T) -> T { id(x) }"
  done
  echo 'fn main() -> u8 {'
  for i in $(seq 1 60); do
    echo "    let _a$i = f$i(swap(Pair($i as u8, $((i + 1)) as u16)));"
  done
  echo '    7'
  echo '}'
} > app.rt

# build FOLDER THREADS
build() {
  mkdir -p "$1"
  cp app.rt "$1/app.rt"
  (
    cd "$1"
    "$rattle" interface --crate-name core --library-crates core --output core.rti --codegen-output core.rtc "$core"
    "$rattle" bodies --crate-name core --library-crates core --output core.rtb --export-output core.rtg "$core"
    "$rattle" interface --crate-name app --library-crates core --output app.rti --codegen-output app.rtc \
      --interface core.rti --codegen-interface core.rtc app.rt
    "$rattle" bodies --crate-name app --library-crates core --output app.rtb --export-output app.rtg \
      --interface core.rti --codegen-interface core.rtc app.rt
    "$rattle" build --crate-name app --library-crates core --output app.out --unproved -O3 --whole-program \
      --threads "$2" core=core.rti app=app.rti
  )
}

build first 1
build second 16
build third 16
cmp first/app.out second/app.out
cmp second/app.out third/app.out
