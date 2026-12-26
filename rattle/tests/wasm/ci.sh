#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# ci.sh COMPILER OUT: the wasm64 job, from any directory. Nothing in this build has a proof.
set -euo pipefail
[ "$#" = 2 ] || { echo 'usage: ci.sh COMPILER OUT' >&2; exit 1; }
compiler=$(realpath "$1")
# Do not count old modules, or let an earlier writer or library stand in for this compiler's.
mkdir -- "$2"
out=$(realpath "$2")
cd "$(dirname "$0")/../.."
for program in "$compiler" build/cargo/release/antt; do
  [ -x "$program" ] || { echo "error: missing $program from bootstrap" >&2; exit 1; }
done

bash tests/wasm/tools.sh "$out/tools"
export PATH="$out/tools/bin:$PATH" CARGO_NET_OFFLINE=true CARGO_RATTLE_HOME="$out/home"
unset TARGET RATTLE_STD NAME ROOT EXPORTS
for tool in node wasmtime wasm-tools; do "$out/tools/bin/$tool" --version; done
timeout 300 bash tests/wasm/spec/run.sh "$out/tools/spec"

# run.sh compares the native output in expected.txt with Node, and checks refusals too. Ink reuses its writer and std.
modules=$out/modules
bash tests/wasm/run.sh "$compiler" "$modules"
bash examples/wasm_ink/build.sh "$compiler" "$modules"

# Run the same libraries through the package a user gets, with precompiled std instead of sources. Include std's
# own cases here: they use the same exports, expectations and traps as the standalone tests/wasm/std/run.sh.
bash tests/wasm/package.sh "$compiler" "$out/package"
project=$modules/libraries
mkdir "$project"
for crate in exports imports e2e; do cp -R "tests/wasm/$crate" "$project/"; done
mkdir "$project/std_cases"
cp -R tests/wasm/std/src "$project/std_cases/"
cat > "$project/Rattle.json" <<'JSON'
{
  "name": "libraries",
  "version": "0.1.0",
  "crates": {
    "exports": {"path": "exports", "deps": ["std"]},
    "imports": {"path": "imports", "deps": ["std"]},
    "e2e": {"path": "e2e", "deps": ["std"]},
    "std_cases": {"path": "std_cases", "deps": ["std"]}
  }
}
JSON
cargo=$(realpath ../stack/cargo-rattle/cargo-rattle)
web=wasm64-unknown-unknown
(cd "$project" && python3 -B "$cargo" build --offline --compiler "$out/package" --target "$web")
built=$project/target/$web/debug

bash tests/wasm/validate.sh "$modules"
bash tests/wasm/test_validate.sh "$modules/wasm_cases.wasm"
for crate in exports imports e2e; do timeout 300 node "tests/wasm/$crate.mjs" "$built/$crate.wasm"; done
timeout 300 node tests/wasm/std/check.mjs "$built/std_cases.wasm"
timeout 300 node tests/wasm/wasmtime.mjs "$modules" --package "$built"
timeout 300 node tests/wasm/ink.mjs "$modules"
