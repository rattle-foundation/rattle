# Darwin (macOS Apple silicon) library-call contracts

A separate Lean 4 library (`Darwin`) inside `arm64-model/` specifying macOS Apple silicon
`libSystem.B.dylib` call contracts over `A64.State`, for `_write` and `_read`.

## Layout and layering

- `Darwin/Signature.lean` — minimal Darwin signature shapes (`symbol`, `mirName`, `Width`, `Param`).
- `Darwin/Rows.lean` — the `libSystem` row table for `write` and `read`.
- `Darwin/Read.lean` — returned prefix, capacity, framing, failure and a short-read witness. See [READ.md](READ.md).
- `Darwin/Call.lean` — `StackWindowNoWrap`, `Requires`, `CallContract`, and reply/framing lemmas.
  Imports `A64` (`A64.run`, `A64.loaded`, `A64.Returns`), never `A64Test`.
- `Darwin/Checks.lean` — named satisfiability witnesses and counter-witness refutations.
- `Darwin/Startup.lean` — the first six instructions at two image offsets, under the supplied entry states.
- [Entry to main](ENTRY-PATH.md) — a checked startup trace with two scripted library replies.
- [File sum](FILE-SUM.md) — a two-byte replay from image entry to the exit request.
- [Exit](EXIT.md) — transfer to the C exit service, conditional status and native probe.
- [Write stub](WRITE.md) — entry, success and error paths, the linked bytes and examples.
- `Darwin/Axioms.lean` — build-failing gate scanning non-internal-detail `Darwin.*` theorems,
  definitions, opaques, and axioms in its imported environment (`Darwin.Signature`, `Darwin.Rows`,
  `Darwin.Call`, `Darwin.Checks`, `Darwin.Read`, `Darwin.Exit`, `Darwin.Startup`, `Darwin.FileSum`, `Darwin.EntryPath`, `Darwin.Write.*`) to ensure only Lean's core axioms (`propext`,
  `Classical.choice`, `Quot.sound`) are used and no `axiom` is declared. A declaration that is
  `private`, or whose name is not under `Darwin`, is not scanned itself: a `sorry` in it is caught
  only when a scanned declaration depends on it. It also checks the imports of loaded `A64.*`
  modules to forbid `A64` from importing `Darwin`. A separately built module outside
  `Darwin/Axioms.lean`'s import closure escapes inspection, so every new `Darwin` module must be
  imported by `Darwin/Axioms.lean`.
- `probes/probe_read.c` — separate C observation of returned data and guards, recorded in [READ.md](READ.md).
- `CLAIM.md` — plain-English trusted write claim (what is trusted, what is proved, what is outside
  `A64.State`, and the note on 32-bit `int` returns).
- `probes/` — Apple silicon probes backing the trusted fields of the `write` contract (`run.sh`,
  `probe_syscalls.c`, `probe_syscalls_call.S`, `probe_write_call.S`, `probe_write_abi.c`), with
  verbatim Apple M5 Pro / macOS 27.0.1 output and source SHA-256 digests in `probes/output/`.

`Darwin` may import `A64`, never the other way round: `A64` stays an OS-agnostic processor model.
Lake does not enforce this: both libraries are in one package, and a plain (non-`module`) file
under `A64/` that imports a `Darwin` module builds. Two things hold it today. Every `A64` file is
a `module` file and the `Darwin` files are not, so Lean refuses such an import. And
`Darwin/Axioms.lean` rejects any `A64.*` module in its own import closure that imports a
`Darwin.*` module; an `A64` module that nothing under `Darwin` imports is not seen by that check.

The files under `darwin/` are plain Lean files (not `module` files), like `A64Test`, because `A64`
currently has no `@[expose]` annotations and `run`/`loaded` do not unfold from a `module` file;
the maintainer may prefer to switch them if `A64` exposes those definitions later.

## Building

From `arm64-model/`:

```sh
lake build
```

`Darwin` is listed in `defaultTargets` in `arm64-model/lakefile.toml`, so `lake build` and
`python3 -B tools/ci/lean.py arm64-model` build `A64`, `A64Test`, and `Darwin` (including
`Darwin.Axioms`) together.
