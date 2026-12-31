#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Coverage-guided fuzzing of stack/ws, with rustc and the libFuzzer that comes with clang (on Debian or Ubuntu:
# apt install clang libclang-rt-dev). No crate is used.
#   sh fuzz/run.sh frame|encode [seconds]
set -eu
target=${1:?name a target: frame or encode}
seconds=${2:-60}
here=$(cd "$(dirname "$0")" && pwd)
# A program is built here and run from here, so no other user may write to it: not a fixed name in /tmp.
umask 077
out=${FUZZ_OUT:-${XDG_CACHE_HOME:-${HOME:?set HOME or FUZZ_OUT}/.cache}/rattle-fuzz-ws}/$target
mkdir -p "$out/corpus" "$out/seeds"
coverage="-Cembed-bitcode=no -Cpasses=sancov-module -Cllvm-args=-sanitizer-coverage-level=4 -Cllvm-args=-sanitizer-coverage-inline-8bit-counters
    -Cllvm-args=-sanitizer-coverage-pc-table -Cllvm-args=-sanitizer-coverage-trace-compares"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name compress -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../compress/src/lib.rs" -o "$out/libcompress.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name http -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../http/src/lib.rs" -o "$out/libhttp.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name ws -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern compress="$out/libcompress.rlib" --extern http="$out/libhttp.rlib" \
    "$here/../src/lib.rs" -o "$out/libws.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 -C opt-level=2 -C debug-assertions -C overflow-checks $coverage -L "$out" --extern ws="$out/libws.rlib" \
    -C linker=clang -C link-arg=-fsanitize=fuzzer "$here/$target.rs" -o "$out/fuzz"
case $target in
frame)
    # The size of the pieces, the end that reads, the limit, then a masked "hello" from a client, a ping, a close
    # and a text message in two fragments.
    printf '\001\000\020\201\205\000\000\000\000hello' > "$out/seeds/text"
    printf '\001\000\020\211\200\000\000\000\000' > "$out/seeds/ping"
    printf '\001\000\020\210\202\000\000\000\000\003\350' > "$out/seeds/close"
    printf '\001\000\020\001\203\000\000\000\000abc\200\202\000\000\000\000de' > "$out/seeds/fragments"
    ;;
encode)
    # The size of the pieces, then a text message in one frame, a binary one in four, and a ping with a pong.
    printf '\001\000\005hello' > "$out/seeds/text"
    printf '\002\061\001a\001b\001c\001d' > "$out/seeds/fragments"
    printf '\001\002\003abc' > "$out/seeds/control"
    ;;
esac
exec "$out/fuzz" -max_total_time="$seconds" -max_len=20000 -timeout=10 -artifact_prefix="$out/" "$out/corpus" "$out/seeds"
