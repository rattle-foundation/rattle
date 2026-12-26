// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node exports.mjs MODULE: checks the module of exports/src/lib.rs that `build_wasm` wrote.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const module = new WebAssembly.Module(readFileSync(process.argv[2]));
assert.deepEqual(WebAssembly.Module.imports(module), []);
const names = WebAssembly.Module.exports(module).map((it) => it.name).sort();
assert.deepEqual(names, ["add", "answer", "memory", "primes_below", "report", "report_bytes", "stops"]);

const { exports } = new WebAssembly.Instance(module);
assert.equal(exports.add(2, 3), 5);
assert.equal(exports.add(0xffffffff, 2), 1);
assert.equal(exports.primes_below(100), 25);
assert.equal(exports.primes_below(1_000_000), 78498);
assert.equal(exports.answer(), 42n);
assert.throws(() => exports.stops(), (error) => error instanceof WebAssembly.RuntimeError && error.message === "unreachable");
const report = new Uint8Array(exports.memory.buffer, Number(exports.report.value), Number(exports.report_bytes.value));
assert.match(new TextDecoder().decode(report), /the reason/);
console.log("exports: ok");
