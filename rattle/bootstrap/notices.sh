#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Copies the licenses and notices of everything in build/rattle and build/checked.tar.gz to build/notices,
# which has to go wherever those go. It needs a network, but no build.

set -euo pipefail
shopt -s inherit_errexit
export LC_ALL=C

cd "$(dirname "$0")/.."
rattle=$PWD out=$PWD/build/notices work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
rm -rf "$out"
mkdir -p build "$work"/{notices,fetch}
scratch=$work/fetch/Cargo.toml

# antt's folder chooses the toolchain, and has the lock file.
cd ../antt
musl=x86_64-unknown-linux-musl
toolchain=$(rustc --print sysroot)

fail() {
  echo "notices.sh: $1" >&2
  exit 1
}

# copy FROM TO FILE.. keeps each file's path below FROM.
copy() {
  local file
  for file in "${@:3}"; do
    case $file in
      ''|/*|..|../*|*/..|*/../*) fail "expected a path below $1: $file" ;;
    esac
  done
  mkdir -p "$work/notices/$2"
  env -C "$1" cp -P --parents -- "${@:3}" "$work/notices/$2"
}

# copy_found FROM TO FIND_ARGS... keeps paths relative to FROM and checks find's status.
copy_found() {
  local files=()
  [ ! -L "$1" ] || fail "expected a directory rather than a symbolic link: $1"
  (cd -- "$1" && find -P . "${@:3}" -printf '%P\0') > "$work/files"
  mapfile -d '' -t files < "$work/files"
  [ "${#files[@]}" -gt 0 ] || fail "no license or notice files in $1"
  copy "$1" "$2" "${files[@]}"
}

# Makes a scratch package whose dependencies are the lines on the standard input.
depend_on() {
  rm -f "$work/fetch/Cargo.lock"
  { printf '[package]\nname = "fetch"\nedition = "2024"\n[lib]\npath = "none.rs"\n[workspace]\n[dependencies]\n' && cat; } > "$scratch"
}

# Prints the name and version of each outside crate that the image depends on.
locked_crates() {
  sed -En '1,/^\[dependencies\]/d; /^\[/q; s|"[^"]*antt/crates|"'"$PWD"'/crates|; p' "$rattle/bootstrap/image/Cargo.toml" | depend_on
  cargo fetch --quiet --locked
  install -m 644 Cargo.lock "$work/fetch"
  cargo tree --quiet --offline --manifest-path "$scratch" --target $musl --edges normal,no-proc-macro --no-dedupe --prefix none |
    sed -En 's/^(\S+) v(\S+)$/\1 \2/p' | grep .
}

# The same for the standard library, whose own notice leaves some out. Its files hold their paths.
toolchain_crates() {
  grep -ahoE '/rust/deps/[a-z0-9_-]+-[0-9.]+/' "$toolchain/lib/rustlib/$musl"/lib/*.r{lib,meta} |
    sed -E 's|.*/(.*)-(.*)/|\1 \2|' | grep -vE '^(getopts|rustc-literal-escaper) ' # Only tests and macros link these.

  # The toolchain has its own copy of this, without a license file. So we use a release's.
  echo compiler_builtins 0.1.160
}

# copy_crate NAME VERSION, and print its row. Cargo only unpacks the crate.
copy_crate() {
  local manifest license
  echo "$1 = { version = \"=$2\", default-features = false }" | depend_on
  manifest=$(cargo metadata --quiet --format-version 1 --filter-platform $musl --manifest-path "$scratch" |
    grep -o "[^\"]*/$1-$2/Cargo.toml")

  license=$(sed -En 's/^license = "(.*)"/\1/p' "$manifest")
  [[ $license =~ ^(MIT|Apache-2\.0|LLVM-exception|Unlicense|0BSD|Zlib|OR|AND|WITH|[ ()/])+$ ]] ||
    fail "someone has to read the license of $1 $2: $license"

  copy_found "${manifest%/*}" "crates/$1-$2" -type f \
    \( -name 'LICEN[CS]E*' -o -name 'UNLICEN[CS]E*' -o -name 'NOTICE*' -o -name 'COPY*' -o -name 'AUTHORS*' \)
  echo "| $1 | $2 | $license |"
}

# copy_notices FROM TO copies the licenses and notices outside FROM/build.
copy_notices() {
  copy_found "$1" "$2" -path ./build -prune -o -type f \
    \( -name 'LICEN[CS]E*' -o -name 'UNLICEN[CS]E*' -o -name 'NOTICE*' \
       -o -name 'COPYING*' -o -name 'COPYRIGHT*' -o -name 'AUTHORS*' \)
}

copy_notices "$rattle" rattle
copy . antt LICENSE NOTICE.md
copy_notices third_party antt/third_party

# The checked logic has the model's table of system calls.
copy_notices ../x86-model x86-model

copy "$toolchain/share/doc/rust" toolchain COPYRIGHT-library.html \
  licenses/{Apache-2.0,BSD-2-Clause,LLVM-exception,MIT,NCSA,Unicode-3.0}.txt

crates=$(locked_crates; toolchain_crates)
{
  sed "s/TOOLCHAIN/$(rustc --version)/" "$rattle/bootstrap/notices.md"
  sort -u <<< "$crates" | while read -r name version; do copy_crate "$name" "$version"; done
} > "$work/notices/README.md"

mv "$work/notices" "$out"
echo "The notices are in build/notices."
