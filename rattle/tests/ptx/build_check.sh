#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Compiles the kernels of kernels/, device/, programs/ and driver/ to PTX with `emit_ptx` (the last argument), and
# checks that the compiler or `emit_ptx` refuses the crates of refused/. CI has no GPU, so it doesn't run them: see
# gpu_check.sh and run_stack.sh, which do.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
here=$(realpath -s "$(dirname "$0")")
library=$here/../../library
emit_ptx=$(realpath -s "${@: -1}")
work=$1
mkdir -p "$work"
cd "$work"

options=(--library-crates core)
"$rattle" interface "${options[@]}" --crate-name core --output core.interface "$library/core/src/lib.rt"
"$rattle" codegen-interface "${options[@]}" --crate-name core --output core.codegen-interface "$library/core/src/lib.rt"
"$rattle" bodies "${options[@]}" --crate-name core --output core.bodies "$library/core/src/lib.rt"
options+=(--interface core.interface --codegen-interface core.codegen-interface)

"$rattle" interface "${options[@]}" --crate-name operations --output operations.interface "$here/operations/lib.rt"
"$rattle" codegen-interface "${options[@]}" --crate-name operations --output operations.codegen-interface \
    "$here/operations/lib.rt"
"$rattle" bodies "${options[@]}" --crate-name operations --output operations.bodies "$here/operations/lib.rt"
"$rattle" bodies "${options[@]}" --interface operations.interface --codegen-interface operations.codegen-interface \
    --crate-name kernels --lossy-casts kernels --output kernels.bodies "$here/kernels/lib.rt"

"$emit_ptx" --crate-name kernels --output kernels.ptx kernels.bodies operations.bodies core.bodies
"$emit_ptx" --crate-name kernels --output again.ptx kernels.bodies operations.bodies core.bodies
cmp kernels.ptx again.ptx
# It writes over none of its inputs.
cp kernels.bodies before
for output in kernels.bodies ./kernels.bodies; do
    if "$emit_ptx" --crate-name kernels --output "$output" kernels.bodies operations.bodies core.bodies 2>input.err; then
        echo "$output: emit_ptx wrote over its input"
        exit 1
    fi
    grep -qF "writing $output would overwrite an input, kernels.bodies" input.err || { cat input.err; exit 1; }
    cmp kernels.bodies before
done

for kernel in vector_add parameters copies lossy_casts of_u8 of_i8 of_u16 of_i16 of_u32 of_i32 of_u64 of_i64 of_f32 \
    of_f64 of_control of_calls of_arrays fields block_sums atomics_u32 atomics_i32 atomics_u64 atomics_i64 \
    atomics_f32 atomics_f64 exchanges_u32 exchanges_i32 exchanges_u64 exchanges_i64 vec_aggregates mixed_aggregate; do
    grep -q "^\.visible \.entry $kernel(" kernels.ptx || { echo "no kernel $kernel"; exit 1; }
done
for crate in programs driver; do
    "$rattle" bodies "${options[@]}" --crate-name "$crate" --output "$crate.bodies" "$here/$crate/lib.rt"
    "$emit_ptx" --crate-name "$crate" --output "$crate.ptx" "$crate.bodies" core.bodies
done
for kernel in sha256 life sort_step sum_blocks add_totals matmul; do
    grep -q "^\.visible \.entry $kernel(" programs.ptx || { echo "no kernel $kernel"; exit 1; }
done
grep -q "add\.rn\.f32" kernels.ptx
grep -q "bar\.sync 0;" kernels.ptx
grep -q "^\.extern \.shared \.align 16 \.b8 rattle_shared\[\];" kernels.ptx
# Aligned 16-byte and 8-byte aggregates emit vector loads/stores and stay in registers (no `.local` spill).
vec_body=$(awk '/^\.visible \.entry vec_aggregates\(/{flag=1} flag{print} /^\}$/ && flag{exit}' kernels.ptx)
for pattern in 'ld\.v4\.u32' 'st\.v4\.u32' 'ld\.v2\.u64' 'st\.v2\.u64' 'ld\.v2\.u32' 'st\.v2\.u32' 'shl\.b64'; do
    grep -q "$pattern" <<< "$vec_body" || { echo "vec_aggregates: missing $pattern"; exit 1; }
done
if grep -q "\.local" <<< "$vec_body"; then
    echo "vec_aggregates: aligned aggregate spilled to local memory"
    exit 1
fi
# A 16-byte aligned aggregate mixing `f64` and `f32` keeps vectorized global copies and falls back to `.local`.
mixed_body=$(awk '/^\.visible \.entry mixed_aggregate\(/{flag=1} flag{print} /^\}$/ && flag{exit}' kernels.ptx)
for pattern in 'ld\.v2\.u64' 'st\.v2\.u64' '\.local'; do
    grep -q "$pattern" <<< "$mixed_body" || { echo "mixed_aggregate: missing $pattern"; exit 1; }
done
fields_body=$(awk '/^\.visible \.entry fields\(/{flag=1} flag{print} /^\}$/ && flag{exit}' kernels.ptx)
grep -qE '\[%rd[0-9]+\+8\]' <<< "$fields_body" || { echo "fields: missing folded immediate offset"; exit 1; }

"$rattle" interface "${options[@]}" --crate-name gpu --output gpu.interface "$library/gpu/src/lib.rt"
"$rattle" codegen-interface "${options[@]}" --crate-name gpu --output gpu.codegen-interface "$library/gpu/src/lib.rt"
"$rattle" bodies "${options[@]}" --crate-name gpu --output gpu.bodies "$library/gpu/src/lib.rt"
with_gpu=("${options[@]}" --interface gpu.interface --codegen-interface gpu.codegen-interface)
"$rattle" bodies "${with_gpu[@]}" --crate-name device --output device.bodies "$here/device/lib.rt"
"$emit_ptx" --crate-name device --output device.ptx device.bodies gpu.bodies core.bodies
for kernel in vector_add saxpy; do
    grep -q "^\.visible \.entry $kernel(" device.ptx || { echo "no kernel $kernel"; exit 1; }
done
# The pointers of saxpy's slices are held in registers. In the thread's memory, a loop would reload them at each turn.
if grep -q "\.local" device.ptx; then
    echo "device.ptx: a struct is in the thread's memory"
    exit 1
fi

# The compiler itself refuses this one, before `emit_ptx`.
if "$rattle" bodies "${with_gpu[@]}" --crate-name host_pointer --output host_pointer.bodies \
    "$here/refused/host_pointer.rt" 2>host_pointer.err; then
    echo "host_pointer: a host's pointer became a DevicePtr"
    exit 1
fi
grep -q "has no visible field" host_pointer.err || { echo "host_pointer:"; cat host_pointer.err; exit 1; }

refused() {
    local name=$1 reason=$2
    "$rattle" bodies "${with_gpu[@]}" --crate-name "$name" --output "$name.bodies" "$here/refused/$name.rt"
    if "$emit_ptx" --crate-name "$name" --output "$name.ptx" "$name.bodies" gpu.bodies core.bodies 2>"$name.err"; then
        echo "$name: emit_ptx accepted it"
        exit 1
    fi
    grep -q "$reason" "$name.err" || { echo "$name:"; cat "$name.err"; exit 1; }
    [[ ! -e $name.ptx ]]
}

refused result "returns a value"
refused recursion "calls itself"
refused foreign "has no body for a GPU"
refused wide "128-bit"
refused nothing "has no kernel"
refused builtin "with types other than its own"
refused win64 "extern \"win64\""
refused twice "two kernels have this name"
refused dynamic 'a function pointer or a `dyn`'
refused indirect 'a function pointer or a `dyn`'
refused host_static "uses a static"
refused thread_local "uses a static"
refused assert "it may panic"
refused panic_in_call "it may panic"
refused unwrap "it may panic"
refused overflow "it may panic"

# The heap and the operating system are in `std` and the crates under it.
libraries=core,os,access,heap,global,alloc,std
with_std=(--library-crates "$libraries" --interface core.interface --codegen-interface core.codegen-interface)
linked=(core.bodies)
for crate in os access heap global alloc std; do
    for step in interface codegen-interface bodies; do
        "$rattle" "$step" "${with_std[@]}" --crate-name "$crate" --output "$crate.$step" "$library/$crate/src/lib.rt"
    done
    with_std+=(--interface "$crate.interface" --codegen-interface "$crate.codegen-interface")
    linked=("$crate.bodies" "${linked[@]}")
done

refused_with_std() {
    local name=$1 reason=$2
    "$rattle" bodies "${with_std[@]}" --crate-name "$name" --output "$name.bodies" "$here/refused/$name.rt"
    if "$emit_ptx" --crate-name "$name" --output "$name.ptx" "$name.bodies" "${linked[@]}" 2>"$name.err"; then
        echo "$name: emit_ptx accepted it"
        exit 1
    fi
    grep -q "$reason" "$name.err" || { echo "$name:"; cat "$name.err"; exit 1; }
    [[ ! -e $name.ptx ]]
}

refused_with_std allocation "has no body for a GPU"
refused_with_std output "uses a static"
