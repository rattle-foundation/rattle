#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Coverage-guided fuzzing of stack/json, with rustc and the libFuzzer that comes with clang (on Debian or Ubuntu:
# apt install clang libclang-rt-dev). No crate is used.
#   sh fuzz/run.sh value [seconds]
set -eu
target=${1:?name a target: value}
seconds=${2:-60}
here=$(cd "$(dirname "$0")" && pwd)
# A program is built here and run from here, so no other user may write to it: not a fixed name in /tmp.
umask 077
out=${FUZZ_OUT:-${XDG_CACHE_HOME:-${HOME:?set HOME or FUZZ_OUT}/.cache}/rattle-fuzz-json}/$target
mkdir -p "$out/corpus" "$out/seeds"
coverage="-Cembed-bitcode=no -Cpasses=sancov-module -Cllvm-args=-sanitizer-coverage-level=4 -Cllvm-args=-sanitizer-coverage-inline-8bit-counters
    -Cllvm-args=-sanitizer-coverage-pc-table -Cllvm-args=-sanitizer-coverage-trace-compares"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name json -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../src/lib.rs" -o "$out/libjson.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 -C opt-level=2 -C debug-assertions -C overflow-checks $coverage --extern json="$out/libjson.rlib" \
    -C linker=clang -C link-arg=-fsanitize=fuzzer "$here/$target.rs" -o "$out/fuzz"
case $target in
value)
    printf '{"a":1,"b":[true,null],"c":"x"}' > "$out/seeds/object"
    printf '[[[[]]]]' > "$out/seeds/nested"
    printf '[-1.5e3,0.0,12345678901234]' > "$out/seeds/numbers"
    printf '"\\u00e9\\ud83d\\ude00"' > "$out/seeds/escaped"
    ;;
esac
exec "$out/fuzz" -max_total_time="$seconds" -max_len=20000 -timeout=10 -artifact_prefix="$out/" "$out/corpus" "$out/seeds"
