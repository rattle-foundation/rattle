#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Coverage-guided fuzzing of stack/compress, with rustc and the libFuzzer that comes with clang (on Debian or
# Ubuntu: apt install clang libclang-rt-dev). No crate is used.
#   sh fuzz/run.sh read|write [seconds]
set -eu
target=${1:?name a target: read or write}
seconds=${2:-60}
here=$(cd "$(dirname "$0")" && pwd)
# A program is built here and run from here, so no other user may write to it: not a fixed name in /tmp.
umask 077
out=${FUZZ_OUT:-${XDG_CACHE_HOME:-${HOME:?set HOME or FUZZ_OUT}/.cache}/rattle-fuzz-compress}/$target
mkdir -p "$out/corpus" "$out/seeds"
coverage="-Cembed-bitcode=no -Cpasses=sancov-module -Cllvm-args=-sanitizer-coverage-level=4 -Cllvm-args=-sanitizer-coverage-inline-8bit-counters
    -Cllvm-args=-sanitizer-coverage-pc-table -Cllvm-args=-sanitizer-coverage-trace-compares"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name compress -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../src/lib.rs" -o "$out/libcompress.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 -C opt-level=2 -C debug-assertions -C overflow-checks $coverage --extern compress="$out/libcompress.rlib" \
    -C linker=clang -C link-arg=-fsanitize=fuzzer "$here/$target.rs" -o "$out/fuzz"
case $target in
read)
    # The limit on the output, then "hello" as a stored DEFLATE block, and then bytes that are no stream at all.
    printf '\040\001\005\000\372\377hello' > "$out/seeds/stored"
    printf '\377\377\001\000' > "$out/seeds/junk"
    ;;
write)
    printf 'hello' > "$out/seeds/text"
    printf 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' > "$out/seeds/repeat"
    ;;
esac
exec "$out/fuzz" -max_total_time="$seconds" -max_len=20000 -timeout=10 -artifact_prefix="$out/" "$out/corpus" "$out/seeds"
