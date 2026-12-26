// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// Exercise the page's calls without a browser. Compare the pixels in the two engines, not just their addresses.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { run } from "./wasmtime/run.mjs";

const dir = process.argv[2];
const module = new WebAssembly.Module(readFileSync(`${dir}/ink.wasm`));
const ink = new WebAssembly.Instance(module).exports;
const side = ink.side();
assert.equal(side, 96); // The canvas of index.html.

// A host inside Wasmtime reads the same RGBA words as the page. Fold each frame into a 32-bit checksum.
let checks = `(module instance $ink $program)
(register "ink" $ink)
(assert_return (invoke $ink "side") (i32.const ${side}))
(module
  (import "ink" "memory" (memory i64 0))
  (import "ink" "pixels" (func $pixels (result i64)))
  (func (export "frame") (result i32) (local $at i64) (local $end i64) (local $sum i32)
    (local.set $at (call $pixels))
    (local.set $end (i64.add (local.get $at) (i64.const ${side * side * 4})))
    (loop $next
      (local.set $sum (i32.mul (i32.xor (local.get $sum) (i32.load (local.get $at))) (i32.const 16777619)))
      (local.set $at (i64.add (local.get $at) (i64.const 4)))
      (br_if $next (i64.lt_u (local.get $at) (local.get $end))))
    (local.get $sum)))\n`;

function draw(name, ...args) {
    ink[name](...args);
    const at = ink.pixels();
    assert.equal(typeof at, "bigint");
    const pixels = new Uint32Array(ink.memory.buffer, Number(at), side * side);
    assert.ok(pixels.every((pixel) => pixel >>> 24 === 255));
    assert.ok(pixels.some((pixel) => pixel !== pixels[0]), "blank frame");
    const sum = pixels.reduce((value, pixel) => Math.imul(value ^ pixel, 16777619), 0);
    checks += `(invoke $ink "${name}" ${args.map((n) => `(i32.const ${n})`).join(" ")})\n`;
    checks += `(assert_return (invoke "frame") (i32.const ${sum}))\n`;
    return sum;
}

const first = draw("start", 0, 1);
const evolved = draw("run", 8);
assert.notEqual(evolved, first);
const touched = draw("touch", 0, 0);
assert.notEqual(touched, evolved);
assert.notEqual(draw("sprinkle"), touched);
assert.equal(draw("start", 0, 1), first);
assert.equal(draw("run", 8), evolved);
run(dir, "ink", checks);
console.log("Ink: matching frames in Node and Wasmtime, including touch and restart");
