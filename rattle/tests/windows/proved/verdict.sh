#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Makes the verdict of `sum` for Windows, on a copy, and compares its text with sum.verdict.txt. Then it checks that false
# variants of the program are refused, and so is each program that a verdict for Windows can't be about. It runs on Linux
# and makes no .exe.
set -euo pipefail

work=$1
shift
logic=(--untracked --logic-hashes "$LOGIC_HASHES")
while (($#)); do
    logic+=(--logic "$1=$2")
    shift 2
done

source=$(dirname "$0")
here=$work/programs
out=$work/out
mkdir -p "$out" "$here"
cp -rL "$source"/../../../library/core "$source"/{sum,winapi} "$here"
chmod -R u+w "$here"
edited=()
axioms=(--axiom winapi)

# step STEP CRATE ARGUMENT...
step() {
    "$RATTLE" $1 --target x86_64-windows --library-crates core --crate-name $2 --threads 8 --output "$out/$2.$1" "${@:3}"
}

proving_step() {
    step "$@" "${logic[@]}" --checked-logic "$out/core.logic"
}

# antt_files FOLDER OPTION
antt_files() {
    [[ ! -d $here/$1 ]] || find "$here/$1" -name '*.antt' -printf "$2 %P=%p\n" | sort
}

# build_crate CRATE BELOW...
build_crate() {
    local crate=$1 root=$(ls "$here/$1"/src/{lib,main}.rt 2> /dev/null) name
    local source=() contracts=()
    for name in "${@:2}"; do
        source+=(--interface "$out/$name.interface" --codegen-interface "$out/$name.codegen-interface")
        contracts+=(--contracts "$out/$name.contracts")
    done
    source+=("$root")

    step interface $crate "${source[@]}" && step codegen-interface $crate "${source[@]}" || return
    if [[ $root == */main.rt ]]; then
        proving_step theorem $crate "${source[@]}" "${contracts[@]}" $(antt_files $crate/specs --spec) $(antt_files $crate/proofs --antt)
        return
    fi
    # `--sliced` lets the verdict take only what it reaches of core.
    local sliced=()
    [[ $crate != core ]] || sliced=(--sliced)
    local impls=$(antt_files $crate/proofs --antt | sed -n 's#^--antt Impls#--antt ../proofs/Impls#p')
    proving_step contracts $crate "${source[@]}" "${contracts[@]}" $(antt_files $crate/specs --antt) $impls &&
        proving_step theorem $crate "${sliced[@]}" "${source[@]}" "${contracts[@]}" --contracts "$out/$crate.contracts" \
            --then-typing $(antt_files $crate/proofs --antt) || return
    if [[ $crate == core ]]; then
        cp "$out/core.theorem" "$out/core.typing"
    else
        proving_step typing $crate "${contracts[@]}" "$out/$crate.theorem"
    fi
}

build() {
    build_crate winapi core && build_crate $1 core winapi &&
        proving_step verdict $1 "${axioms[@]}" "$out"/{core,winapi}.typing "$out/$1.theorem"
}

restore() {
    local file
    for file in "${edited[@]}"; do
        cp "$work/original/$file" "$here/$file"
    done
    edited=()
    axioms=(--axiom winapi)
}

# edit FILE OLD NEW
edit() {
    local text=$(< "$here/$1")
    [[ $text == *"$2"* ]] || { echo "$1 doesn't have: $2"; return 1; }
    edited+=("$1")
    printf '%s\n' "${text//"$2"/"$3"}" > "$here/$1"
}

# fails PROGRAM TITLE REASON... Each reason is text that the first error must have, and no verdict may be left.
fails() {
    rm -f "$out/$1.verdict"
    if build $1 2> "$work/errors"; then
        echo "$1 gets a verdict, and shouldn't: $2"
        return 1
    fi
    [[ ! -e $out/$1.verdict ]] || { echo "a refused program left a verdict: $2"; return 1; }
    local first=$(awk '/^error/ { count++ } count == 1' "$work/errors") reason
    for reason in "${@:3}"; do
        [[ $first == *"$reason"* ]] || { cat "$work/errors"; echo "expected: $reason"; return 1; }
    done
    echo "$1 fails:  $2"
    restore
}

# program NAME: a program with no proofs, whose source is the standard input. It has no claim but that it is safe.
program() {
    mkdir -p "$here/$1/src"
    cat > "$here/$1/src/main.rt"
}

cp -r "$here" "$work/original"
"$RATTLE" logic --crate-name core --library-crates core --threads 8 --output "$out/core.logic" "${logic[@]}"
build_crate core

build sum 2> "$work/errors" || { cat "$work/errors"; exit 1; }
diff "$source/sum.verdict.txt" "$out/sum.verdict"
# Whoever runs the step sees the same text.
while IFS= read -r line; do
    grep -qF -- "$line" "$work/errors" || { cat "$work/errors"; echo "not printed: $line"; exit 1; }
done < "$source/sum.verdict.txt"
echo 'sum gets its verdict'

edit sum/src/main.rt '⊎ (result ≡ 254) }' '}'
fails sum 'a contract that leaves out a status' '`main`'

axioms=(--axiom winapi::ReadFile --axiom winapi::CloseHandle)
fails sum 'an import that no --axiom allows' 'winapi::CreateFileW' 'no `--axiom` allows that'

program silent <<'END'
fn main() -> u8 { 0 }
END
fails silent 'a program that calls nothing of Windows' 'only for a build for x86_64-linux'

program unix <<'END'
unsafe extern "C" { #[total] safe fn getpid() -> i32; }
fn main() -> u8 { let _id = getpid(); 0 }
END
axioms=(--axiom unix)
fails unix 'an import in the convention of C' getpid

program linux <<'END'
use winapi::GetLastError;
#[system_call = "getpid"]
unsafe fn getpid() -> isize;
fn main() -> u8 { let _error = GetLastError(); let _id = unsafe { getpid() }; 0 }
END
fails linux 'a system call of Linux' getpid

program inputs <<'END'
use winapi::GetLastError;
fn main() -> u8 { let _error = GetLastError(); let _bounds = unsafe { core::operations::inputs() }; 0 }
END
fails inputs 'a program that names its inputs' inputs

program callback <<'END'
use winapi::GetLastError;
extern "win64" fn called(x: u32) -> u32 { x }
fn main() -> u8 { let _error = GetLastError(); let _f: extern "win64" fn(u32) -> u32 = called; 0 }
END
fails callback 'a function for Windows to call' called

. "$source/sum/variants.sh"
check_sum
