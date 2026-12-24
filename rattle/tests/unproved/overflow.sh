#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that an unproved executable which runs out of stack says so on standard error, as Rust does, and still ends
# with SIGTRAP (status 133), and that a program which doesn't overflow prints nothing. The proved runtime keeps its
# silent `int3`: `compiler/backend/runtime/tests/src/stacks.rt` checks that. It runs the programs, so it needs a
# sandbox.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/core")
mkdir -p "$1"
cd "$1"

# `main` recurses without end, unless it is told not to. The sum keeps the call from being a jump.
cat > app.rt << 'END'
use core::hint::black_box;

fn deeper(depth: u64) -> u64 {
    if depth == 0 { 0 } else { deeper(depth - 1) + black_box(1) }
}

fn main() -> u8 {
    let depth = if black_box(true) { u64::MAX } else { 10 };
    if deeper(depth) == 7 { 1 } else { 0 }
}
END

cat > fine.rt << 'END'
use core::hint::black_box;

fn deeper(depth: u64) -> u64 {
    if depth == 0 { 0 } else { deeper(depth - 1) + black_box(1) }
}

fn main() -> u8 {
    if deeper(black_box(1000)) == 1000 { 0 } else { 1 }
}
END

printf "thread 'main' has overflowed its stack\nfatal runtime error: stack overflow\n" > expected

for level in "" --baseline -O3; do
    "$rattle" build --unproved $level --crate-name app --output "overflows$level" "core=$core.rti" app=app.rt,core
    status=0
    "./overflows$level" > out 2> errors || status=$?
    [[ $status == 133 ]] || { echo "overflows$level ended with $status, not 133"; exit 1; }
    # At -O3 the proved runtime is linked, which stops with `int3` and says nothing; the other levels say what happened.
    if [[ $level == -O3 ]]; then
        [[ ! -s errors ]] || { echo "overflows$level said:"; cat errors; exit 1; }
    else
        cmp errors expected || { echo "overflows$level said:"; cat errors; exit 1; }
    fi
    [[ ! -s out ]] || { echo "overflows$level wrote to standard output"; exit 1; }

    "$rattle" build --unproved $level --crate-name app --output "fine$level" "core=$core.rti" app=fine.rt,core
    status=0
    "./fine$level" > out 2> errors || status=$?
    [[ $status == 0 && ! -s out && ! -s errors ]] || { echo "fine$level ended with $status and wrote something"; exit 1; }
done

# A failed write changes nothing: standard error is closed, and the program ends the same way.
status=0
"./overflows" 2>&- || status=$?
[[ $status == 133 ]] || { echo "with standard error closed it ended with $status, not 133"; exit 1; }
