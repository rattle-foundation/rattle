// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node imports.mjs MODULE: runs the module of imports/src/lib.rs under Node's WASI. It writes `Hello, world!`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { WASI } from "node:wasi";

const module = new WebAssembly.Module(readFileSync(process.argv[2]));
const imports = WebAssembly.Module.imports(module).map((it) => `${it.module}.${it.name}`);
assert.deepEqual(imports.sort(), ["env.host_double", "wasi_snapshot_preview1.fd_write"]);

const wasi = new WASI({ version: "preview1" });
let asked = 0;
const host_double = (number) => {
  asked += 1;
  return number * 2;
};
const instance = new WebAssembly.Instance(module, { ...wasi.getImportObject(), env: { host_double } });
wasi.start(instance);
assert.equal(instance.exports.doubled_and_one(20), 41);
assert.equal(asked, 1);
console.log("imports: ok");
