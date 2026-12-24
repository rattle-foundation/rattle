#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# antt_macos_test.sh ARCHIVE VERSION SHORT: does what the README of the package says, in an empty folder, with no Rust on the path and
# an empty home. Exit status 0 only if every check passed. Written for bash 3.2 (the one that macOS ships) and for GNU bash.
# TARGET (default aarch64-macos) names the package folder; the test of this script on Linux sets it.
set -u
archive=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
version=$2 short=$3 target=${TARGET:-aarch64-macos}
work=$(mktemp -d "${TMPDIR:-/tmp}/antt-test.XXXXXX")
cp "$archive" "$work/"
[ -f "$archive.sha256" ] && cp "$archive.sha256" "$work/"
home=$work/home; mkdir -p "$home"
failed=0
ok() { echo "ok     $1"; }
bad() { echo "FAILED $1"; failed=$((failed + 1)); }
status() { if [ "$2" = "$3" ]; then ok "$1 (exit $2)"; else bad "$1: exit $2, wanted $3"; fi; }
sums() { if command -v shasum > /dev/null; then shasum -a 256 "$@"; else sha256sum "$@"; fi; }
# nothing of the runner's toolchain: only the system folders, an empty home
run() { env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME="$home" TMPDIR="$work" ANTT_CACHE_DIR="${ANTT_CACHE_DIR:-$work/cache}" "$@"; }

cd "$work" || exit 1
for tool in cargo rustc rustup; do
  if env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin sh -c "command -v $tool" > /dev/null 2>&1; then bad "$tool is on the test's path"; else ok "no $tool on the test's path"; fi
done
if [ -f "antt-$target.tar.gz.sha256" ]; then sums -c "antt-$target.tar.gz.sha256" > /dev/null; status "archive checksum" $? 0; fi
tar xzf "antt-$target.tar.gz"; status "unpack" $? 0
cd "antt-$target" || exit 1
sums -c --quiet SHA256SUMS; status "SHA256SUMS" $? 0
grep -q " \*antt$" SHA256SUMS && grep -q " \*antt-core$" SHA256SUMS && ok "SHA256SUMS lists antt and antt-core" || bad "SHA256SUMS lists antt and antt-core"

[ -s licenses/antt-crates/README.md ] && find licenses/antt-crates -path '*libmimalloc-sys*' -name LICENSE | grep -q c_src && ok "the licenses of the linked crates are there" || bad "a license of a linked crate is missing"

run ./antt --version > "$work/version.txt" 2>&1; status "antt --version" $? 0
head -n 1 "$work/version.txt"
want="antt $version+$short"
case "$(head -n 1 "$work/version.txt")" in "$want"*) ok "the version line starts with '$want'";; *) bad "the version line does not start with '$want'";; esac
[ "$(sed -n 's/^version //p' VERSION)" = "$version" ] && ok "VERSION says $version" || bad "VERSION does not say $version"

run ./antt check lib > "$work/lib1.txt" 2>&1; status "antt check lib" $? 0
tail -n 1 "$work/lib1.txt"
run ./antt check lib > "$work/lib2.txt" 2>&1; status "antt check lib, second time" $? 0
if grep -q 'cannot tell which build it is' "$work/lib2.txt"; then bad "the cache cannot tell which build this is"; else ok "the cache can tell which build this is"; fi
if grep -Eq "library .std.: ([0-9]+) module\(s\) \(\1 unchanged, loaded from the cache" "$work/lib2.txt"; then ok "the second run loads every module of std from the cache"; else bad "the second run did not load std from the cache"; fi

run ./antt check examples/first-proof > "$work/first.txt" 2>&1; status "the right first proof" $? 0
tail -n 2 "$work/first.txt"
run ./antt check examples/wrong-proof > "$work/wrong.txt" 2>&1; status "the wrong first proof is refused" $? 1
grep -q TypeMismatch "$work/wrong.txt" && ok "the refusal says TypeMismatch" || bad "the refusal does not say TypeMismatch"
run ./antt check examples/does-not-exist > /dev/null 2>&1; status "a folder that is not there is a call error" $? 2

run ./antt-core --help > "$work/core-help.txt" 2>&1; status "antt-core --help" $? 2
# antt-core reads a whole cache folder, so it gets one that holds the standard library alone (the refused example leaves a refusal in the other)
ANTT_CACHE_DIR="$work/core-cache" run ./antt check lib > /dev/null 2>&1; status "antt check lib into a cache of its own" $? 0
run ./antt-core --show std.Nat.add_comm "$work/core-cache" > "$work/core.txt" 2>&1; status "antt-core --show std.Nat.add_comm" $? 0
grep -q 'std.Nat.add_comm' "$work/core.txt" && grep -q '^checked: [0-9]* items' "$work/core.txt" && ok "antt-core printed the theorem and counted the items it checked" || bad "antt-core's output has no theorem or no count"

echo
[ "$failed" = 0 ] && { echo "all checks passed"; rm -rf "$work"; exit 0; }
echo "$failed check(s) failed; the files are in $work"
exit 1
