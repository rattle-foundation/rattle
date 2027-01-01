#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that each target has rustc's values of `cfg` and of `std::env::consts` (README.md says where those are from).
# It builds std for each target and interprets main.rs, so it needs no machine of the target. If this machine runs
# the target's programs, it builds and runs one too. And `std` without a target's constants has to be refused.
# edge_cases.rs, interpreted the same way, has the numbers that std takes and gives, and nofollow.rs, built and run, a flag that a
# program picks by the target's name. device.rs is built and run too, for the number of a device.
set -euo pipefail
export LC_ALL=C

here=$(cd "$(dirname "$0")" && pwd)
library=$(cd "$here/../../../../library" && pwd)
folder=$(cd "$(dirname "$RATTLE")" && pwd)
rattle=$folder/$(basename "$RATTLE")
mkdir -p "$1"
cd "$1"
names=(--library-crates core,os,access,heap,global,alloc,std)
crates=(core: os:core global:core access:core,os alloc:core,global heap:core,os,access,alloc std:core,os,access,heap,global,alloc)
failed=0

fails() {
    echo "FAILED: $1"
    failed=1
}

# rustc's lines, with the differences that are meant.
expected_cfg() {
    # Rattle sets none of these: the names that are unstable or that aren't about the target,
    # `target_has_atomic_primitive_alignment`, which a stable rustc prints too, and the processor's features, since it
    # has no `std::arch`.
    grep -vE '^(fmt_debug|overflow_checks|relocation_model|target_feature|target_has_atomic|target_has_atomic_.*|target_has_reliable_.*|target_has_threads|target_object_format|target_thread_local|ub_checks)(=|$)' "$here/rustc/$1.txt" > rustc.lines
    grep -E '^target_has_atomic=' "$here/rustc/$1.txt" >> rustc.lines
    # A panic doesn't unwind, `core` has no 128-bit atomic, and `target_env` is empty as it was for x86_64-linux.
    sed -e 's/^panic="unwind"$/panic="abort"/' -e '/^target_has_atomic="128"$/d' -e 's/^target_env="gnu"$/target_env=""/' rustc.lines | sort
}

# step STEP TARGET CRATE DEPENDENCIES ROOT [OPTION...]
step() {
    local step=$1 target=$2 crate=$3 below=() dependency
    for dependency in ${4//,/ }; do
        below+=(--interface "$dependency.rti" --codegen-interface "$dependency.rtc")
    done
    "$rattle" "$step" --target "$target" --crate-name "$crate" "${names[@]}" --threads 4 ${below[@]+"${below[@]}"} "${@:6}" "$5"
}

# interpreted TARGET EXPECTED: builds std and main.rs for the target, and interprets the program.
interpreted() {
    local it crate below root
    for it in "${crates[@]}"; do
        crate=${it%%:*} below=${it#*:} root=$library/${it%%:*}/src/lib.rt
        step interface "$1" "$crate" "$below" "$root" --codegen-output "$crate.rtc" --output "$crate.rti" || return 1
        step mir "$1" "$crate" "$below" "$root" --output "$crate.mir" || return 1
    done
    step mir "$1" app core,std "$here/main.rs" --env "app/EXPECTED=$2" --output app.mir || return 1
    "$rattle" interpret --crate-name app "${names[@]}" --output app.outcome {core,os,global,access,alloc,heap,std,app}.mir || return 1
    [[ $(cat app.outcome) == "returned 0" ]]
}

# edge TARGET: interprets edge_cases.rs, with the std that `interpreted` has built.
edge() {
    step mir "$1" app core,std "$here/edge_cases.rs" --output app.mir || return 1
    "$rattle" interpret --crate-name app "${names[@]}" --output app.outcome {core,os,global,access,alloc,heap,std,app}.mir || return 1
    [[ $(cat app.outcome) == "returned 0" ]] || { cat app.outcome; return 1; }
}

# refused TARGET FILE: `std` without the file of its constants doesn't build for the target, and the error names it. The
# crates below it are those of `interpreted`.
refused() {
    rm -rf lacking
    cp -RL "$library/std/src" lacking
    chmod -R u+w lacking
    rm "lacking/env/$2"
    ! step interface "$1" std core,os,access,heap,global,alloc lacking/lib.rt --output lacking.rti 2> errors || return 1
    grep -F "there is no lacking/env/$2, which this target needs" errors || { cat errors; return 1; }
}

# built TARGET EXPECTED PROGRAM: builds the program from the sources, and runs it.
built() {
    local it crate below listed=()
    for it in "${crates[@]}"; do
        crate=${it%%:*} below=${it#*:}
        listed+=("$crate=$library/$crate/src/lib.rt${below:+,$below}")
    done
    "$rattle" build --unproved --target "$1" --crate-name app "${names[@]}" --env "app/EXPECTED=$2" --edition app/2024 \
        --output app.built "${listed[@]}" "app=$here/$3,core,std" && ./app.built
}

case $(uname -sm) in
"Darwin arm64") native=arm64-macos ;;
"Linux x86_64") native=x86_64-linux ;;
"Linux aarch64") native=aarch64-linux ;;
*) native= ;;
esac

# A command that fails in the list of a `for` would end nothing.
targets=$("$rattle" --print target-list) || { echo "FAILED: $rattle doesn't list its targets"; exit 1; }
[[ -n $targets ]] || fails "the list of targets is empty"
for target in $targets; do
    table=$target
    [[ $target != arm64-linux ]] || table=aarch64-linux
    case $target in
    x86_64-linux) own= ;;
    x86_64-windows) own=consts.windows.rt ;;
    # `std` takes and gives x86-64 Linux's numbers on ARM64 Linux, so the values are that target's there.
    aarch64-linux | arm64-linux) own=consts.aarch64-linux.rt table=x86_64-linux ;;
    *) own=consts.$table.rt ;;
    esac
    constants=$(sed -n "s/^$table //p" "$here/consts.txt")
    if [[ ! -e $here/rustc/$table.txt || -z $constants ]]; then
        fails "$target: no values of rustc in $here"
        continue
    fi

    if "$rattle" --print cfg --target "$target" > found 2>&1 && expected_cfg "$table" | diff - found; then
        echo "ok: $target: cfg"
    else
        cat found
        fails "$target: cfg"
    fi

    expected="cfg $(cut -d' ' -f1-3 <<< "$constants") consts $constants"
    if interpreted "$target" "$expected"; then echo "ok: $target: program"; else fails "$target: program, not $expected"; fi
    if edge "$target"; then echo "ok: $target: std's numbers"; else fails "$target: std's numbers"; fi
    if [[ -n $own ]]; then
        if refused "$target" "$own"; then echo "ok: $target: needs $own"; else fails "$target: builds without $own"; fi
    fi
    if [[ $target == "$native" ]]; then
        for program in main.rs nofollow.rs device.rs; do
            if built "$target" "$expected" "$program"; then echo "ok: $target: $program, built and run"; else fails "$target: $program, built and run"; fi
        done
    fi
done

# With no `--target` it is x86_64-linux, for `--print cfg` as for the steps.
"$rattle" --print cfg > found
expected_cfg x86_64-linux | diff - found || fails "the default target's cfg"
exit $failed
