#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# rattle_macos_cross.sh CHECKOUT GIVEN_RATTLE ANTT OUTDIR
#
# Builds the compiler for macOS on Linux, with no Mac and no binary of anybody's but the project's own Linux compiler:
#   1. writes the computed crates and the logic tables with the Python scripts of rattle/bootstrap/macos (the same that a Mac runs),
#   2. has GIVEN_RATTLE (the Linux compiler of an earlier preview) compile the bootstrap compiler of the checkout, as `bootstrap.sh GIVEN` does,
#   3. has that compiler compile the whole compiler to MIR and link it as an arm64 Mach-O (stage A, "build_rattle.py build-rattle"),
#   4. checks the Mach-O: arm64, signed, every page hash right.
# OUTDIR gets rattle (the Mach-O), antt.shims, generated.tar (the computed crates) and cross.txt (the checksums). VERSION and COMMIT
# are put into the compiler like the Linux build does. Runs where Python 3.11 and bash are, and needs no network.
set -euo pipefail
checkout=$(cd "$1" && pwd); given=$(realpath "$2"); antt=$(realpath "$3"); mkdir -p "$4"; out=$(cd "$4" && pwd)
tools=$(cd "$(dirname "$0")" && pwd)
export SOURCE_ROOT=$checkout
cd "$checkout/rattle"
export LC_ALL=C
echo "== generated crates and tables"
python3 -B bootstrap/macos/generate_mounts.py
python3 -B bootstrap/macos/generate_sources.py "$antt"
# The compiler for Linux links a stand-in in the place of the ARM64 backend (compiler/backend/arm64/stub). The compiler that writes
# the Mach-O needs the real one, so the two build files of this scratch checkout name it, as generate_sources.py does for a Mac.
sed -i 's#//compiler/backend/arm64/stub:arm64_macos#//compiler/backend/arm64:arm64_macos#' compiler/cli/BUILD.bazel compiler/cli/rattle/BUILD.bazel
grep -q '//compiler/backend/arm64:arm64_macos' compiler/cli/BUILD.bazel compiler/cli/rattle/BUILD.bazel || { echo "the real ARM64 backend is not named in the build files"; exit 1; }
mkdir -p build/stage1
echo "== stage 1: the bootstrap compiler, by $("$given" --version)"
# shellcheck disable=SC1091
source bootstrap/steps.sh
compile "$given" build/stage1 compiler/cli/bootstrap
link "$given" build/stage1 bootstrap
echo "== stage A: the compiler for macOS, linked here"
: > "$out/libantt_facade.placeholder"
python3 -B "$tools/rattle_macos_package.py" stage build/stage1/bootstrap build/macA -j "$(nproc)" --dylib "$out/libantt_facade.placeholder"
python3 -B "$tools/rattle_macos_package.py" macho build/macA/rattle
cp build/macA/rattle build/macA/antt.shims "$out/"
tar cf "$out/generated.tar" build/compiler build/call-table
{
  echo "given compiler  $(sha256sum "$given" | cut -d' ' -f1)  $("$given" --version)"
  echo "bootstrap       $(sha256sum build/stage1/bootstrap | cut -d' ' -f1)"
  echo "stage A rattle  $(sha256sum build/macA/rattle | cut -d' ' -f1)"
  echo "stage A shims   $(sha256sum build/macA/antt.shims | cut -d' ' -f1)"
} | tee "$out/cross.txt"
