// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node e2e.mjs MODULE: calls the library of e2e/src/lib.rs with numbers, and with a slice through a pointer. A page can
// import `check` and give it the module's bytes.

function equal(actual, expected) {
  if (actual !== expected) throw new Error(`${actual}, expected ${expected}`);
}

export async function check(bytes) {
  const { instance } = await WebAssembly.instantiate(bytes, {});
  const { add, reserve, sum, memory } = instance.exports;
  equal(add(2, 3), 5);
  // A `usize` and a pointer are `BigInt`.
  const at = reserve(100_000n);
  equal(typeof at, "bigint");
  const numbers = new Uint32Array(memory.buffer, Number(at), 100_000);
  numbers.forEach((_, index) => (numbers[index] = index));
  equal(sum(at, 100_000n), 4_999_950_000n);
  // The first word must be included and the high bit must not extend the sign.
  numbers[0] = 0xffff_ffff;
  equal(sum(at, 100_000n), 9_294_917_295n);
}

if (globalThis.process?.argv[1]?.endsWith("e2e.mjs")) {
  const { readFileSync } = await import("node:fs");
  await check(readFileSync(process.argv[2]));
  console.log("e2e: ok");
}
