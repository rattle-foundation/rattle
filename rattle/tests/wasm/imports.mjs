// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node imports.mjs MODULE: runs the module of imports/src/lib.rs, which calls two functions of JavaScript.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const module = new WebAssembly.Module(readFileSync(process.argv[2]));
const imports = WebAssembly.Module.imports(module).map((it) => `${it.module}.${it.name}`);
assert.deepEqual(imports.sort(), ["env.host_double", "env.host_sum"]);

let memory;
const env = {
  host_double: (number) => number * 2,
  // A pointer and a `usize` arrive as `BigInt`.
  host_sum: (at, count) => {
    assert.equal(count, 3n);
    return new Uint32Array(memory.buffer, Number(at), Number(count)).reduce((sum, it) => sum + BigInt(it), 0n);
  },
};
const { exports } = new WebAssembly.Instance(module, { env });
memory = exports.memory;
assert.equal(exports.doubled_and_one(20), 41);
assert.equal(exports.summed_by_the_host(), 15n);
console.log("imports: ok");
