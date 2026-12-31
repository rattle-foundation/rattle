#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Coverage-guided fuzzing of stack/rpc, with rustc and the libFuzzer that comes with clang (on Debian or Ubuntu:
# apt install clang libclang-rt-dev). No crate is used.
#   sh fuzz/run.sh urlencoded|multipart [seconds]
set -eu
target=${1:?name a target: urlencoded or multipart}
seconds=${2:-60}
here=$(cd "$(dirname "$0")" && pwd)
# A program is built here and run from here, so no other user may write to it: not a fixed name in /tmp.
umask 077
out=${FUZZ_OUT:-${XDG_CACHE_HOME:-${HOME:?set HOME or FUZZ_OUT}/.cache}/rattle-fuzz-rpc}/$target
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
rustc --edition 2024 --crate-type rlib --crate-name json -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../json/src/lib.rs" -o "$out/libjson.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name runtime -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../runtime/src/lib.rs" -o "$out/libruntime.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name no_panic -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage "$here/../../no-panic/src/lib.rs" -o "$out/libno_panic.rlib"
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
rustc --edition 2024 --crate-type rlib --crate-name session -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" --extern http="$out/libhttp.rlib" \
    --extern no_panic="$out/libno_panic.rlib" --extern server="$out/libserver.rlib" \
    "$here/../../session/src/lib.rs" -o "$out/libsession.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name client -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern crypto="$out/libcrypto.rlib" --extern http="$out/libhttp.rlib" --extern server="$out/libserver.rlib" \
    --extern tls="$out/libtls.rlib" --extern ws="$out/libws.rlib" --extern x509="$out/libx509.rlib" \
    "$here/../../client/src/lib.rs" -o "$out/libclient.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 --crate-type rlib --crate-name rpc -C opt-level=2 -C debug-assertions -C overflow-checks \
    $coverage -L "$out" --extern client="$out/libclient.rlib" --extern http="$out/libhttp.rlib" --extern json="$out/libjson.rlib" \
    --extern server="$out/libserver.rlib" --extern session="$out/libsession.rlib" --extern ws="$out/libws.rlib" \
    "$here/../src/lib.rs" -o "$out/librpc.rlib"
# shellcheck disable=SC2086
rustc --edition 2024 -C opt-level=2 -C debug-assertions -C overflow-checks $coverage -L "$out" --extern rpc="$out/librpc.rlib" \
    -C linker=clang -C link-arg=-fsanitize=fuzzer "$here/$target.rs" -o "$out/fuzz"
case $target in
urlencoded)
    printf 'a=1&b=hello+world&c=%%41' > "$out/seeds/fields"
    printf 'q=%%20x&q=2&empty=' > "$out/seeds/repeated"
    ;;
multipart)
    # The length of the boundary, the boundary, then a body: one field, and one file whose content type is given.
    printf '\003xyz--xyz\r\nContent-Disposition: form-data; name="a"\r\n\r\n1\r\n--xyz--\r\n' > "$out/seeds/field"
    printf '\003xyz--xyz\r\nContent-Disposition: form-data; name="f"; filename="n"\r\nContent-Type: text/plain\r\n\r\nhi\r\n--xyz--\r\n' > "$out/seeds/file"
    ;;
esac
exec "$out/fuzz" -max_total_time="$seconds" -max_len=20000 -timeout=10 -artifact_prefix="$out/" "$out/corpus" "$out/seeds"
