#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# tools.sh DIR: the only downloads of the wasm64 tests. Linux x86-64. Check before unpacking or running anything.
set -euo pipefail

list=$(realpath "$(dirname "$0")/spec/files.sha256")
mkdir "$1"
cd "$1"

download() {
  curl -fsSL --proto '=https' --retry 3 --max-time 180 -o "$1" "$2"
  echo "$3  $1" | sha256sum -c -
}

node="node-v24.24.0-linux-x64"
tools="wasm-tools-1.264.0-x86_64-linux"
time="wasmtime-v52.0.1-x86_64-linux"
releases=https://github.com/bytecodealliance
download "$node.tar.xz" "https://nodejs.org/dist/v24.24.0/$node.tar.xz" \
  e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17
download "$tools.tar.gz" "$releases/wasm-tools/releases/download/v1.264.0/$tools.tar.gz" \
  cd8f0476b2cf39b5ea938b1617cfd26b288323049ba623db111b49da718fd4a1
download "$time.tar.xz" "$releases/wasmtime/releases/download/v52.0.1/$time.tar.xz" \
  d9ba28a44c5eef07c6ca9290264433087895a601aef48ba7ea37d92922fdca9b
mkdir bin
tar -xf "$node.tar.xz" -C bin --strip-components=2 "$node/bin/node"
tar -xf "$tools.tar.gz" -C bin --strip-components=1 "$tools/wasm-tools"
tar -xf "$time.tar.xz" -C bin --strip-components=1 "$time/wasmtime"

spec=https://raw.githubusercontent.com/WebAssembly/spec/9d36019973201a19f9c9ebb0f10828b2fe2374aa/test/core
while read -r sum file; do
  mkdir -p "spec/$(dirname "$file")"
  download "spec/$file" "$spec/$file" "$sum"
done < "$list"
