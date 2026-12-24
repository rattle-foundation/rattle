// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
// Modified by the Open Rattle contributors, 2026.
//
// Runs `antt check` on the fixtures in the WebAssembly build, under Node's WASI, and says where its
// verdict differs from the native build's: the same files, the same flags, the exit status and the
// printed lines compared. A fixture on which they differ, or on which the module traps, is a failure;
// the module is not to go to a web page while any is left.
//
//   node tools/wasm/fixtures.mjs --wasm target/wasm32-wasip1/release/antt.wasm \
//        --native target/release/antt [--jobs 8] [--filter TEXT] [--cache DIR] [--limit N]
//
// Without --native it only runs the module and reports exit statuses next to what the directory says
// (accept/ 0, reject/ 1). Run it from antt's folder. Node 22.22.3 or later (exnref exceptions).
import { WASI } from "node:wasi";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { Worker, isMainThread, parentPort, workerData } from "node:worker_threads";

const here = process.cwd();

function arg(name, fallback) {
  const i = process.argv.indexOf(`--${name}`);
  return i < 0 ? fallback : process.argv[i + 1];
}

function walk(dir, out) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1))) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (e.name.endsWith(".antt")) out.push(p);
  }
}

/** The flags that a fixture's header asks for (`-- flags: --allow-holes`). */
function flagsOf(file) {
  const flags = [];
  for (const line of fs.readFileSync(file, "utf8").split("\n").slice(0, 12)) {
    const m = /^-- flags:\s*(.*)$/.exec(line);
    if (m) flags.push(...m[1].trim().split(/\s+/).filter(Boolean));
  }
  return flags;
}

/** The lines that tell a verdict: the times and the paths of this machine are not part of it. */
function normal(text) {
  return text
    .replaceAll("\r\n", "\n")
    .split("\n")
    .map((l) => l.replace(/\b\d+(\.\d+)?\s?(ms|s|µs|us)\b/g, "T").replace(/\/tmp\/[^\s:]*/g, "TMP"))
    .join("\n")
    .trim();
}

async function runWasm(module, file, flags, cache) {
  const out = path.join(os.tmpdir(), `antt-wasm-${process.pid}-${Math.random().toString(36).slice(2)}`);
  const fd = fs.openSync(out, "w+");
  const wasi = new WASI({
    version: "preview1",
    args: ["antt", "check", ...flags, file],
    env: { ANTT_CACHE_DIR: "/cache" },
    preopens: { "/": here, "/cache": cache },
    stdout: fd,
    stderr: fd,
    returnOnExit: true,
  });
  let status;
  let trap = null;
  try {
    const instance = await WebAssembly.instantiate(module, wasi.getImportObject());
    status = wasi.start(instance);
  } catch (e) {
    trap = String(e && e.message ? e.message : e);
    status = -1;
  }
  fs.closeSync(fd);
  const text = fs.readFileSync(out, "utf8");
  fs.unlinkSync(out);
  return { status, text, trap };
}

function runNative(bin, file, flags, cache) {
  const r = spawnSync(bin, ["check", ...flags, file], {
    cwd: here,
    env: { ...process.env, ANTT_CACHE_DIR: cache },
    encoding: "utf8",
    maxBuffer: 1 << 28,
  });
  return { status: r.status ?? -1, text: (r.stdout ?? "") + (r.stderr ?? "") };
}

async function job({ wasm, native, cacheWasm, cacheNative, files }) {
  const module = await WebAssembly.compile(fs.readFileSync(wasm));
  const results = [];
  for (const file of files) {
    const rel = path.relative(here, file).replaceAll("\\", "/");
    const flags = flagsOf(file);
    const w = await runWasm(module, rel, flags, cacheWasm);
    const n = native ? runNative(native, rel, flags, cacheNative) : null;
    const expected = rel.includes("/reject/") ? 1 : rel.includes("/accept/") ? 0 : null;
    results.push({
      file: rel,
      wasm: w.status,
      trap: w.trap,
      native: n ? n.status : null,
      expected,
      same: n ? n.status === w.status && normal(n.text) === normal(w.text) : null,
      wasmText: w.text.slice(0, 600),
      nativeText: n ? n.text.slice(0, 600) : null,
    });
  }
  return results;
}

if (isMainThread) {
  const wasm = arg("wasm");
  const native = arg("native", null);
  const jobs = Number(arg("jobs", 4));
  const filter = arg("filter", "");
  const limit = Number(arg("limit", 0));
  const cacheWasm = path.resolve(arg("cache", path.join(os.tmpdir(), "antt-wasm-cache")));
  const cacheNative = path.resolve(arg("native-cache", path.join(os.tmpdir(), "antt-native-cache")));
  fs.mkdirSync(cacheWasm, { recursive: true });
  fs.mkdirSync(cacheNative, { recursive: true });
  let files = [];
  walk(path.join(here, "fixtures"), files);
  files = files.filter((f) => f.replaceAll("\\", "/").includes(filter));
  // the core fixtures and the surface ones: a project's own files (Lib.antt, modules) are checked as files too
  if (limit) files = files.slice(0, limit);
  const shares = Array.from({ length: jobs }, (_, i) => files.filter((_, k) => k % jobs === i));
  const all = (
    await Promise.all(
      shares.map(
        (share) =>
          new Promise((resolve, reject) => {
            const w = new Worker(new URL(import.meta.url), {
              workerData: { wasm, native, cacheWasm, cacheNative, files: share },
              execArgv: ["--no-warnings"],
            });
            w.on("message", resolve);
            w.on("error", reject);
          }),
      ),
    )
  ).flat();
  const traps = all.filter((r) => r.trap);
  const differs = all.filter((r) => r.same === false);
  const against = all.filter((r) => r.expected !== null && r.wasm !== r.expected && r.wasm !== -1);
  fs.writeFileSync("wasm-fixtures.json", JSON.stringify(all, null, 1));
  console.log(`fixtures run: ${all.length}`);
  console.log(`traps (module died, no verdict): ${traps.length}`);
  if (native) console.log(`differ from native (status or text): ${differs.length}`);
  console.log(`status other than the directory says (accept 0 / reject 1; informational): ${against.length}`);
  for (const r of [...traps, ...differs].slice(0, 40)) {
    console.log(`- ${r.file}: wasm ${r.wasm}${r.trap ? " TRAP " + r.trap : ""}, native ${r.native}`);
  }
  process.exit(traps.length || differs.length ? 1 : 0);
} else {
  parentPort.postMessage(await job(workerData));
}
