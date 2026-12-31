#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that in a build without proofs, a function that trusts its caller's bound tests it: each call past the
# bound panics, and the same call at the bound runs. It runs the programs,
# so it needs a sandbox.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
library=$(realpath -s "$(dirname "$0")/../../library")
mkdir -p "$1"
cd "$1"

libraries=(core os access heap global alloc std)
built=()
for name in "${libraries[@]}"; do
    built+=("$name=${RATTLE_STD:-$library/$name}/$name.rti")
done

# program NAME BODY
program() {
    cat > "$1.rt" << END
use core::hint::black_box;
use core::slice::{SliceIndex, chunk_at_mut, copy_chunk_at, copy_run};
use core::slice::patterns::{middle, middle_mut, split_first_mut, split_last_mut};
use core::slot::{clone_from, copy_from, empty_array, move_from, move_within};
use std::os::linux::{fstat, getcwd, readlink, sendfile, stat};
use std::slot::Slots;
use std::vec::{at, at_mut};
use ::alloc::Gap;

#[unconfined]
fn main() -> u8 {
    $2
    0
}
END
}

build() {
    "$rattle" build --unproved "${@:2}" --crate-name app --library-crates "$(IFS=,; echo "${libraries[*]}")" \
        --output "$1" "${built[@]}" "app=$1.rt,core,alloc,std" 2> notes || { cat notes; exit 1; }
}

array='let mut a = black_box([1u8, 2, 3]);'
vector='let mut v = vec![1u8, 2, 3];'
slots='let mut s = Slots::<u8>::with_capacity(2);'
two='let mut t = empty_array::<u8, 2>(); let mut f = empty_array::<u8, 2>(); let mut o = empty_array::<u8, 1>();'
empty='let mut g = Gap::whole(Vec::<u8>::new());'
one='let mut g = Gap::whole(vec![black_box(1u8)]);'
short='let mut b = [0u8; 8];'
whole='let mut b = [0u8; 144];'
small='let mut b = [0u8; 4];'

# name|a call past the bound|the same call at the bound
cases=(
    "at|$vector black_box(at(&v, black_box(3)));|$vector black_box(at(&v, black_box(2)));"
    "at_value|$vector let h = black_box(at::<u8, std::alloc::Global>); black_box(h(&v, 3));|$vector let h = black_box(at::<u8, std::alloc::Global>); black_box(h(&v, 2));"
    "at_mut|$vector *at_mut(&mut v, black_box(3)) = 9;|$vector *at_mut(&mut v, black_box(2)) = 9;"
    "index|$array black_box(SliceIndex::index(black_box(3usize), &a[..]));|$array black_box(SliceIndex::index(black_box(2usize), &a[..]));"
    "index_mut|$array *SliceIndex::index(black_box(3usize), &mut a[..]) = 9;|$array *SliceIndex::index(black_box(2usize), &mut a[..]) = 9;"
    "index_range|$array black_box(SliceIndex::index(black_box(1usize)..black_box(4), &a[..]));|$array black_box(SliceIndex::index(black_box(1usize)..black_box(3), &a[..]));"
    "chunk_at_mut|$array let c: &mut [u8; 2] = chunk_at_mut(&mut a, black_box(2)); c[0] = 9;|$array let c: &mut [u8; 2] = chunk_at_mut(&mut a, black_box(1)); c[0] = 9;"
    "copy_chunk_at|$array let c: [u8; 2] = copy_chunk_at(&a, black_box(2)); black_box(c);|$array let c: [u8; 2] = copy_chunk_at(&a, black_box(1)); black_box(c);"
    "copy_run_from|$array copy_run(&mut a, black_box(2), 0, 2);|$array copy_run(&mut a, black_box(1), 0, 2);"
    "copy_run_to|$array copy_run(&mut a, 0, black_box(2), 2);|$array copy_run(&mut a, 0, black_box(1), 2);"
    "copy_run_count|$array copy_run(&mut a, 0, 0, black_box(4));|$array copy_run(&mut a, 0, 0, black_box(3));"
    "middle|$array black_box(middle(&a[..], black_box(2), 2));|$array black_box(middle(&a[..], black_box(1), 2));"
    "middle_mut|$array black_box(middle_mut(&mut a[..], 2, black_box(2)));|$array black_box(middle_mut(&mut a[..], 2, black_box(1)));"
    "split_first_mut|$array *split_first_mut(&mut a[..black_box(0)]).0 = 9;|$array *split_first_mut(&mut a[..black_box(1)]).0 = 9;"
    "split_last_mut|$array *split_last_mut(&mut a[..black_box(0)]).0 = 9;|$array *split_last_mut(&mut a[..black_box(1)]).0 = 9;"
    "move_within_from|$two move_within(&mut t, black_box(1), 0, 2);|$two move_within(&mut t, black_box(0), 0, 2);"
    "move_within_to|$two move_within(&mut t, 0, black_box(1), 2);|$two move_within(&mut t, 0, black_box(1), 1);"
    "move_from|$two move_from(&mut t, &mut o);|$two move_from(&mut t, &mut f);"
    "copy_from|$two copy_from(&mut t, black_box(&[1u8, 2, 3]));|$two copy_from(&mut t, black_box(&[1u8, 2]));"
    "clone_from|$two clone_from(&mut t, black_box(&[1u8, 2, 3]));|$two clone_from(&mut t, black_box(&[1u8, 2]));"
    "gap_first_mut|$empty black_box(g.first_mut());|$one black_box(g.first_mut());"
    "gap_drop_first|$empty g.drop_first();|$one g.drop_first();"
    "gap_keep_first|$empty g.keep_first();|$one g.keep_first();"
    "slots_put|$slots s.put(black_box(2), 5);|$slots s.put(black_box(1), 5);"
    "slots_at|$slots s.put(1, 5); black_box(s.at(black_box(2)));|$slots s.put(1, 5); black_box(s.at(black_box(1)));"
    "slots_at_mut|$slots s.put(1, 5); *s.at_mut(black_box(2)) = 6;|$slots s.put(1, 5); *s.at_mut(black_box(1)) = 6;"
    "slots_take|$slots s.put(1, 5); black_box(s.take(black_box(2)));|$slots s.put(1, 5); black_box(s.take(black_box(1)));"
    "slots_into_vec|$slots s.put(0, 5); s.put(1, 5); black_box(s.into_vec(black_box(3)));|$slots s.put(0, 5); s.put(1, 5); black_box(s.into_vec(black_box(2)));"
    "slots_try_grow|$slots black_box(s.try_grow(black_box(1)).is_ok());|$slots black_box(s.try_grow(black_box(2)).is_ok());"
    "fstat|$short black_box(fstat(1, &mut b));|$whole black_box(fstat(1, &mut b));"
    "fstat_value|$short let h = black_box(fstat); black_box(h(1, &mut b));|$whole let h = black_box(fstat); black_box(h(1, &mut b));"
    "stat_unended|$whole black_box(stat(black_box(b\"/\"), &mut b));|$whole black_box(stat(black_box(b\"/\\0\"), &mut b));"
    "stat_two_zeros|$whole black_box(stat(black_box(b\"/\\0.\\0\"), &mut b));|$whole black_box(stat(black_box(b\"/.\\0\"), &mut b));"
    "getcwd|black_box(getcwd(&mut [0u8; 8][..black_box(0)]));|black_box(getcwd(&mut [0u8; 8][..black_box(8)]));"
    "readlink|$small black_box(readlink(b\"/proc/self/exe\\0\", &mut b, black_box(64)));|$small black_box(readlink(b\"/proc/self/exe\\0\", &mut b, black_box(4)));"
    "sendfile|$small black_box(sendfile(1, 0, Some(&mut b), 0));|let mut b = [0u8; 8]; black_box(sendfile(1, 0, Some(&mut b), 0));"
)

failed=0
for case in "${cases[@]}"; do
    IFS='|' read -r name past inside <<< "$case"
    for level in "" -O3; do
        program past "$past"
        build past $level
        status=0
        ./past 2> errors || status=$?
        if [[ $status != 132 ]] || ! grep -q "^panicked: " errors; then
            echo "$name $level: past the bound it ended with $status: $(head -c 300 errors)"
            failed=1
        fi
        program inside "$inside"
        build inside $level
        status=0
        ./inside 2> errors || status=$?
        if [[ $status != 0 ]]; then
            echo "$name $level: at the bound it ended with $status: $(head -c 300 errors)"
            failed=1
        fi
    done
done
exit $failed
