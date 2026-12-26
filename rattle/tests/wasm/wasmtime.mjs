// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node wasmtime.mjs OUT [--std | --package FOLDER]
// OUT holds the modules of run.sh and std/run.sh. --std takes just std_cases.wasm. With --package, take std_cases.wasm
// from FOLDER instead, and also check its three libraries built by cargo rattle. The scripts in wasmtime/ are the hosts.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { run } from "./wasmtime/run.mjs";

const [out, ...args] = process.argv.slice(2);
const stdOnly = args.length === 1 && args[0] === "--std";
const folder = args.length === 2 && args[0] === "--package" && args[1];
if (!out || (args.length && !stdOnly && !folder)) {
  throw new Error("usage: node wasmtime.mjs OUT [--std | --package FOLDER]");
}

const host = (name) => readFileSync(new URL(`wasmtime/${name}.wast`, import.meta.url), "utf8");

function standardLibrary(dir) {
  const checker = join(import.meta.dirname, "std/check.mjs");
  const list = execFileSync(process.execPath, [checker, "--list"], { encoding: "utf8" });
  const cases = list.trim().split("\n").map((line) => line.split(" "));
  // A trap by itself says nothing about the function's signature. Link all the exports with their declared ABI.
  const imports = cases.map(([name]) => `(import "std" "${name}" (func (result i32)))`);
  const checks = cases.map(([name, value]) => {
    const call = `(invoke $case "${name}")`;
    const check = value === "stops"
      ? `(assert_trap ${call} "unreachable")`
      : `(assert_return ${call} (i32.const ${value}))`;
    return `(module instance $case $program)\n${check}`;
  });
  run(dir, "std_cases", `(module instance $std $program)
(register "std" $std)
(module ${imports.join("\n")})
${checks.join("\n")}`, `${checks.length} cases of std and cfg`);
}

function cases() {
  const lines = readFileSync(join(out, "expected.txt"), "utf8").trimEnd().split("\n");
  // src/main.rs prints four seeds in order for each case. Keep the unsigned results as decimal text: i64.const
  // accepts the whole range of u64, whereas Number would round large values.
  const checks = lines.map((line, row) => {
    const index = Math.floor(row / 4);
    const seed = row % 4;
    const [number, input, value, ...name] = line.split(" ");
    if (number !== String(index) || input !== String(seed) || !/^\d+$/.test(value) ||
        BigInt(value) >= (1n << 64n) || !name[0]) {
      throw new Error(`expected.txt:${row + 1}: expected case ${index}, seed ${seed}, u64 and name: ${line}`);
    }
    const call = `(invoke $case "run" (i32.const ${index}) (i64.const ${seed}))`;
    return `(assert_return ${call} (i64.const ${value})) ;; ${name.join(" ")}`;
  });
  if (lines.length % 4) throw new Error("expected.txt: missing seeds for the last case");
  run(out, "wasm_cases", `(module instance $case $program)
(assert_return (invoke $case "count") (i32.const ${lines.length / 4}))
${checks.join("\n")}
${reports()}
${host("addresses")}`, `${lines.length} native results, reports and addresses`);
}

// Look for these bytes in the report of the registered instance, just as check.mjs does after a panic.
function contains(text) {
  const bytes = Buffer.from(text);
  const compare = Array.from(bytes, (b, i) =>
    `        (br_if $next (i32.ne (i32.load8_u offset=${i} (local.get $at)) (i32.const ${b})))`);
  return `(module
  (import "app" "memory" (memory i64 0))
  (import "app" "report" (global $start i64))
  (import "app" "report_bytes" (global $size (mut i64)))
  (func (export "clear") (global.set $size (i64.const 0)))
  (func (export "contains ${text}") (result i32) (local $at i64)
    (local.set $at (global.get $start))
    (loop $search
      (if (i64.gt_u (i64.add (local.get $at) (i64.const ${bytes.length})) (i64.add (global.get $start) (global.get $size)))
        (then (return (i32.const 0))))
      (block $next
${compare.join("\n")}
        (return (i32.const 1)))
      (local.set $at (i64.add (local.get $at) (i64.const 1)))
      (br $search))
    unreachable))
(assert_return (invoke "contains ${text}") (i32.const 1))`;
}

function reports() {
  const panic = (how, ...messages) => `(module instance $case $program)
(register "app" $case)
(assert_trap (invoke $case "stops" (i32.const ${how})) "unreachable")
${messages.map(contains).join("\n")}`;
  const warning = `(assert_return (invoke $case "stops" (i32.const 4)) (i32.const 0))
(assert_return (get $case "report_bytes") (i64.const 9))
${contains("a warning")}`;
  return `${panic(0, "the reason is 3", "main.rs")}
${panic(1, "index out of bounds")}
${panic(2, "ParseIntError")}
${panic(3, "after a long text")}
${panic(5)}
${panic(6)}
(module instance $case $program)
(register "app" $case)
(assert_return (get $case "report_bytes") (i64.const 0))
${warning}
(invoke "clear")
${warning}`;
}

function libraries(dir, prefix) {
  run(dir, "exports", `(module instance $app $program)
(register "app" $app)
(assert_return (invoke $app "add" (i32.const 2) (i32.const 3)) (i32.const 5))
(assert_return (invoke $app "add" (i32.const 0xffffffff) (i32.const 2)) (i32.const 1))
(assert_return (invoke $app "primes_below" (i32.const 100)) (i32.const 25))
(assert_return (invoke $app "primes_below" (i32.const 1000000)) (i32.const 78498))
(assert_return (invoke $app "answer") (i64.const 42))
(assert_trap (invoke $app "stops") "unreachable")
${contains("the reason")}`, `${prefix}exports`);
  for (const name of ["imports", "e2e"]) run(dir, name, host(name), prefix + name);
}

if (!stdOnly) {
  cases();
  libraries(out, "");
  if (folder) libraries(folder, "cargo rattle: ");
}
standardLibrary(folder || out);
console.log("Node only: WebAssembly.Module import/export lists and JS ArrayBuffer/BigInt types; WAST has no JS API.");
