// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node check.mjs MODULE [rust]: checks each export of src/lib.rs, in an instance of its own, since a module that has
// stopped is in no known state. `node check.mjs --list` prints our expectations, a case a line, for other engines. With `rust`, the module is rustc's for wasm32-unknown-unknown, else `build_wasm`'s.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const isList = process.argv[2] === "--list";
const isRust = process.argv[3] === "rust";

const stops = "stops";
const expected = {
  file_open: 1, file_create: 1, file_read: 1, file_write: 1, file_remove: 1, file_rename: 1, file_metadata: 1,
  folder_create: 1, folder_read: 1, path_exists: 1, current_dir: 1, current_exe: 1, home_dir: 1,
  temp_dir: stops, env_args: 1, env_var: 1, env_vars: stops,
  instant_now: stops, system_time_now: stops, sleeps: stops, yields: 1,
  spawn: stops, builder_spawn: 1, scoped_spawn: stops, scope_without_a_thread: 1, parallelism: 1,
  exits: stops, aborts: stops, process_id: stops, command: 1, command_output: 1,
  tcp_connect: 1, tcp_listen: 1, udp_bind: 1, name_lookup: 1,
  prints: 1, reads_standard_input: 1, hash_map: 1, lock_and_channel: 1, constants: 1,
  // wasm64 and 64-bit pointers, or wasm32 and 32-bit ones; then the 15 that hold on both
  conditions: (isRust ? 0b1010 : 0b0101) | (((1 << 15) - 1) << 4),
};
// Where ours is not Rust's: `std::env` has no file of its own for this target. `temp_dir` gives `/tmp`, where nothing
// can be opened, and `vars_os` gives nothing, where Rust's panic.
if (!isRust) Object.assign(expected, { temp_dir: 4, env_vars: 1 });

if (isList) {
  for (const [name, wanted] of Object.entries(expected)) console.log(name, wanted);
  process.exit(0);
}
const module = new WebAssembly.Module(readFileSync(process.argv[2]));
if (!isRust) {
  const functions = WebAssembly.Module.exports(module).filter((item) => item.kind === "function");
  assert.deepEqual(functions.map((item) => item.name).sort(), Object.keys(expected).sort());
}

const failed = [];
for (const [name, wanted] of Object.entries(expected)) {
  const { exports } = new WebAssembly.Instance(module);
  let got;
  try {
    got = exports[name]() >>> 0;
  } catch (error) {
    got = error instanceof WebAssembly.RuntimeError && (isRust || error.message === "unreachable") ? stops : String(error);
  }
  if (got !== wanted) failed.push(`${name}: ${got}, and not ${wanted}`);
}
assert.deepEqual(failed, []);
assert.deepEqual(WebAssembly.Module.imports(module), []);
console.log(`${Object.keys(expected).length} cases of std and cfg: ok`);
