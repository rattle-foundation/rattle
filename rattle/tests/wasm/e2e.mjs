// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node e2e.mjs MODULE: calls the library of e2e/src/lib.rs with numbers, and with a slice through a pointer.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

export async function check(bytes) {
  const { instance } = await WebAssembly.instantiate(bytes, {});
  const { add, reserve, sum, memory } = instance.exports;
  assert.equal(add(2, 3), 5);
  const at = reserve(100_000n);
  assert.equal(typeof at, "bigint");
  const numbers = new Uint32Array(memory.buffer, Number(at), 100_000);
  numbers.forEach((_, index) => (numbers[index] = index));
  assert.equal(sum(at, 100_000n), 4_999_950_000n);
}

await check(readFileSync(process.argv[2]));
console.log("e2e: ok");
