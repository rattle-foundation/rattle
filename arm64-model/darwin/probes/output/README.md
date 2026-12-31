# Recorded Apple Silicon Probe Output (Run 4)

Verbatim, unedited outputs from Run 4 — running the four probe sources in `../`
(`probe_syscalls.c`, `probe_syscalls_call.S`, `probe_write_call.S`, `probe_write_abi.c`) via
`../run.sh` on an **Apple M5 Pro**, **macOS 27.0.1 (26A434)**, **Apple clang version 21.0.0
(`arm64-apple-darwin27.0.0`)** on 25 Dec 2026 (06:01 UTC):

- `source-sha256.txt` — SHA-256 digests of the four probe sources that were compiled and run.
  These four digests match `../probe_syscalls.c`, `../probe_syscalls_call.S`,
  `../probe_write_call.S`, and `../probe_write_abi.c` in this commit byte-for-byte.
- `versions.txt` — `sw_vers`, `sysctl -n machdep.cpu.brand_string`, and `clang --version` (without
  `InstalledDir`).
- `build.txt` — compiler stderr written by `../run.sh` (0 bytes; zero warnings).
- `status.txt` — exit status of every build and run recorded by `../run.sh` (all `exit=0`).
- `p2.txt` — complete stdout of `./probe_syscalls`.
- `p3.txt` — complete stdout of `./probe_write_abi`.
- `images-extra.txt` — follow-up `DYLD_PRINT_LIBRARIES=1` check listing loaded images outside
  `/usr/lib` (only the probe binaries themselves; separate from the recorded `p2.txt`/`p3.txt`
  runs).
- `NOTES.md` — run notes written on the Apple M5 Pro (recording no debugger, no `DYLD_`
  environment variables, `otool -L` naming only `/usr/lib/libSystem.B.dylib`, and SIP enabled).
- `SHA256SUMS` — SHA-256 digests of the eight output files above.

## Context on `NOTES.md`, `../run.sh`, and the four runs

`NOTES.md` was written on the Mac during Run 4 and is kept as it is. Four runs were performed on
this Apple M5 Pro / macOS 27.0.1 machine as `probe_syscalls` was refined; **only Run 4's output
is in this commit**:

- **Run 1** used an earlier `probe_syscalls.c` without the `EAGAIN` check on the pipe-fill loop
  (passing a 4 KiB buffer to the oversized calls and using inline assembly for `_close`/`_openat`).
- **Run 2** added the `EAGAIN` check on the pipe-fill loop to `probe_syscalls.c`, still passing a
  4 KiB buffer and using inline assembly for `_close`/`_openat`.
- **Run 3** updated `probe_syscalls.c` so both oversized calls pass anonymous 2 GiB mappings
  covering the full `INT_MAX + 1` requested length, keeping `O_NONBLOCK` and the `EAGAIN` fill
  check (still using inline assembly for `_close`/`_openat`).
- **Run 4** (this commit's sources) moved `_close` and `_openat` out of inline assembly into
  ordinary Apple ARM64 functions in `../probe_syscalls_call.S` (updating `../probe_syscalls.c` and
  `../run.sh` to link and hash all four sources). `probe_write_call.S` and `probe_write_abi.c`
  stayed byte-identical across all four runs, and `../run.sh` is kept byte-for-byte as it was run
  in Run 4 (including its first comment line).

Comparison across runs (by `cmp`): `p2.txt` and `p3.txt` of Run 4 are byte-identical to Run 3's,
Run 3's to Run 2's, and Run 2's to Run 1's. In `NOTES.md`, "run 3" refers to Run 3 above (not in
this commit), and `probes` in `P=probes` was the scratch copy of `../` used on the Mac.

## Verifying the digests

From `arm64-model/darwin/`, check that the four probe sources in this commit match
`probes/output/source-sha256.txt`:

```sh
shasum -a 256 -c probes/output/source-sha256.txt
# Or compare directly:
shasum -a 256 probes/probe_syscalls.c probes/probe_syscalls_call.S probes/probe_write_call.S probes/probe_write_abi.c
cat probes/output/source-sha256.txt
```

From `arm64-model/darwin/probes/output/`, check the eight output files against `SHA256SUMS`:

```sh
shasum -a 256 -c SHA256SUMS
```
