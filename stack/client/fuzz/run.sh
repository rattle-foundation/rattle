#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Coverage-guided fuzzing of stack/client, with rustc and the libFuzzer that comes with clang (on Debian or Ubuntu:
# apt install clang libclang-rt-dev). No crate is used.
#   sh fuzz/run.sh url|cookie [seconds]
set -eu
target=${1:?name a target: url or cookie}
seconds=${2:-60}
here=$(cd "$(dirname "$0")" && pwd)
# A program is built here and run from here, so no other user may write to it: not a fixed name in /tmp.
umask 077
out=${FUZZ_OUT:-${XDG_CACHE_HOME:-${HOME:?set HOME or FUZZ_OUT}/.cache}/rattle-fuzz-client}/$target
mkdir -p "$out/corpus" "$out/seeds"
coverage="-Cembed-bitcode=no -Cpasses=sancov-module -Cllvm-args=-sanitizer-coverage-level=4 -Cllvm-args=-sanitizer-coverage-inline-8bit-counters
    -Cllvm-args=-sanitizer-coverage-pc-table -Cllvm-args=-sanitizer-coverage-trace-compares"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name foreign -C opt-level=2 "$here/../../foreign/src/lib.rs" -o "$out/libforeign.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name crypto -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern foreign="$out/libforeign.rlib" "$here/../../crypto/src/lib.rs" -o "$out/libcrypto.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name compress -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../compress/src/lib.rs" -o "$out/libcompress.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name http2 -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../http2/src/lib.rs" -o "$out/libhttp2.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name runtime -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../runtime/src/lib.rs" -o "$out/libruntime.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name http -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../http/src/lib.rs" -o "$out/libhttp.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name tls -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" "$here/../../tls/src/lib.rs" -o "$out/libtls.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name x509 -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" --extern tls="$out/libtls.rlib" "$here/../../x509/src/lib.rs" -o "$out/libx509.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name ws -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern compress="$out/libcompress.rlib" --extern http="$out/libhttp.rlib" \
    "$here/../../ws/src/lib.rs" -o "$out/libws.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name datetime -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../datetime/src/lib.rs" -o "$out/libdatetime.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name server -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern http="$out/libhttp.rlib" --extern http2="$out/libhttp2.rlib" --extern runtime="$out/libruntime.rlib" \
    --extern datetime="$out/libdatetime.rlib" "$here/../../server/src/lib.rs" -o "$out/libserver.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name client -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" --extern http="$out/libhttp.rlib" --extern server="$out/libserver.rlib" \
    --extern tls="$out/libtls.rlib" --extern ws="$out/libws.rlib" --extern x509="$out/libx509.rlib" \
    "$here/../src/lib.rs" -o "$out/libclient.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 -C opt-level=2 -C debug-assertions -C overflow-checks $coverage -L "$out" --extern client="$out/libclient.rlib" \
    -C linker=clang -C link-arg=-fsanitize=fuzzer "$here/$target.rs" -o "$out/fuzz"
case $target in
url)
    printf 'http://example.org/a/b?c=1' > "$out/seeds/plain"
    printf 'https://[::1]:8443/x' > "$out/seeds/ipv6"
    printf 'http://127.0.0.1:8080/' > "$out/seeds/ipv4"
    printf 'https://example.org/a/b\000../c' > "$out/seeds/reference"
    ;;
cookie)
    # The number of fields, then a session cookie with a path, and one for the host with a domain.
    printf '\002a=1; Path=/; Secure\000b=2; Domain=example.org\000' > "$out/seeds/fields"
    ;;
esac
exec "$out/fuzz" -max_total_time="$seconds" -max_len=20000 -timeout=10 -artifact_prefix="$out/" "$out/corpus" "$out/seeds"
