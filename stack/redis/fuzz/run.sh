#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Coverage-guided fuzzing of stack/redis, with rustc and the libFuzzer that comes with clang (on Debian or Ubuntu:
# apt install clang libclang-rt-dev). No crate is used.
#   sh fuzz/run.sh reply [seconds]
set -eu
target=${1:?name a target: reply}
seconds=${2:-60}
here=$(cd "$(dirname "$0")" && pwd)
# A program is built here and run from here, so no other user may write to it: not a fixed name in /tmp.
umask 077
out=${FUZZ_OUT:-${XDG_CACHE_HOME:-${HOME:?set HOME or FUZZ_OUT}/.cache}/rattle-fuzz-redis}/$target
mkdir -p "$out/corpus" "$out/seeds"
coverage="-Cembed-bitcode=no -Cpasses=sancov-module -Cllvm-args=-sanitizer-coverage-level=4 -Cllvm-args=-sanitizer-coverage-inline-8bit-counters
    -Cllvm-args=-sanitizer-coverage-pc-table -Cllvm-args=-sanitizer-coverage-trace-compares"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name foreign -C opt-level=2 "$here/../../foreign/src/lib.rs" -o "$out/libforeign.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name crypto -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern foreign="$out/libforeign.rlib" "$here/../../crypto/src/lib.rs" -o "$out/libcrypto.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name tls -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" "$here/../../tls/src/lib.rs" -o "$out/libtls.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name x509 -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" --extern tls="$out/libtls.rlib" "$here/../../x509/src/lib.rs" -o "$out/libx509.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name redis -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" --extern tls="$out/libtls.rlib" --extern x509="$out/libx509.rlib" \
    "$here/../src/lib.rs" -o "$out/libredis.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 -C opt-level=2 -C debug-assertions -C overflow-checks $coverage -L "$out" --extern redis="$out/libredis.rlib" \
    -C linker=clang -C link-arg=-fsanitize=fuzzer "$here/$target.rs" -o "$out/fuzz"
case $target in
reply)
    # The size of the pieces and the four limits, then an array of two bulk strings, an error, and a map.
    printf '\001\002\004\004\004+OK\r\n*2\r\n$3\r\nGET\r\n$1\r\nx\r\n' > "$out/seeds/array"
    printf '\001\002\004\004\004-ERR no such key\r\n' > "$out/seeds/error"
    printf '\001\002\004\004\004%%1\r\n+key\r\n:42\r\n' > "$out/seeds/map"
    ;;
esac
exec "$out/fuzz" -max_total_time="$seconds" -max_len=20000 -timeout=10 -artifact_prefix="$out/" "$out/corpus" "$out/seeds"
