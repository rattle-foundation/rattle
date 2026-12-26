// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

import { spawnSync } from "node:child_process";
import { readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

// Give the WAST checks the exact bytes of DIR/NAME.wasm as $program. Compile once: `module instance` can then
// give each case that might stop a fresh instance.
export function run(dir, name, checks, label = name) {
  const file = resolve(dir, name);
  const bytes = readFileSync(`${file}.wasm`).toString("hex").replace(/../g, "\\$&");
  const script = `${file}.${process.pid}.wast`;
  writeFileSync(script, `(module definition $program binary "${bytes}")\n${checks}`, { flag: "wx" });
  const result = spawnSync("wasmtime", ["wast", "-W", "memory64=y", script], { encoding: "utf8", timeout: 300_000 });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    // Wasmtime gives the line number but not the assertion. Keep the script to reproduce the failure.
    const line = /failed directive on .*:(\d+)/.exec(result.stderr)?.[1];
    if (line > 1) console.error(checks.split("\n")[line - 2]);
    console.error(`wasmtime: ${label} failed`, result.stderr || result.signal);
    process.exit(1);
  }
  unlinkSync(script);
  console.log(`wasmtime: ${label}: ok`);
}
