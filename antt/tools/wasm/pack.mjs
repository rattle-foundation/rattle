// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
// Modified by the Open Rattle contributors, 2026.
//
// Packs what the module needs on a web page into ONE file: the library's sources, the cache that the module itself made of them (`ANTT_CACHE_DIR`),
// and the project that the page's text is checked in. The file is a list of paths and bytes, nothing else; the page unpacks it into the module's file system.
//
//   node tools/wasm/pack.mjs --lib LIBDIR --cache CACHEDIR --out FILE.bin
//
// Format (all numbers little-endian): "ANTTPACK", u32 count, then per file: u16 length of the path, the path (UTF-8, no leading slash), u32 size; then the contents of
// the files in the same order, one after another.
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

function arg(name) {
  const i = process.argv.indexOf(`--${name}`);
  if (i < 0) throw new Error(`--${name} is needed`);
  return process.argv[i + 1];
}

function walk(dir, base, out) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1))) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, base, out);
    else out.push([path.relative(base, p).replaceAll("\\", "/"), fs.readFileSync(p)]);
  }
}

const lib = path.resolve(arg("lib"));
const cache = path.resolve(arg("cache"));
const out = arg("out");
const files = [];
// the library: only what a program imports (the sources of `std` and its native modules), not its README or the real numbers
for (const sub of ["src", "native"]) {
  const part = [];
  walk(path.join(lib, sub), lib, part);
  for (const [p, b] of part) files.push([`lib/${p}`, b]);
}
files.push(["lib/antt-project.json", fs.readFileSync(path.join(lib, "antt-project.json"))]);
{
  const part = [];
  walk(cache, cache, part);
  for (const [p, b] of part) files.push([`cache/${p}`, b]);
}
const enc = new TextEncoder();
files.push(["try/antt-project.json", enc.encode('{"name":"try","mounts":{"std":"../lib","native":"../lib/native"},"native-extensions":["nat"]}\n')]);
files.push(["try/src/Lib.antt", enc.encode("pub mod Try\n")]);

const head = [Buffer.from("ANTTPACK")];
const n = Buffer.alloc(4);
n.writeUInt32LE(files.length);
head.push(n);
for (const [p, b] of files) {
  const raw = Buffer.from(p, "utf8");
  const h = Buffer.alloc(2 + raw.length + 4);
  h.writeUInt16LE(raw.length, 0);
  raw.copy(h, 2);
  h.writeUInt32LE(b.length, 2 + raw.length);
  head.push(h);
}
const all = Buffer.concat([...head, ...files.map(([, b]) => Buffer.from(b))]);
fs.writeFileSync(out, all);
const gz = zlib.gzipSync(all, { level: 9 });
fs.writeFileSync(out + ".gz", gz);
console.log(`${files.length} files, ${all.length} bytes, ${gz.length} bytes gzipped`);
