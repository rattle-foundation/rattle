# A program over contracts for Windows

`sum` reads the file `input.bin` in blocks of up to 4096 bytes and exits with the sum of its bytes modulo 251. It calls `kernel32.dll` through the crate `winapi`, and uses neither `std` nor its layer for Windows.

| Folder | Contents |
|---|---|
| [`winapi`](winapi/src/lib.rt) | `CreateFileW`, `ReadFile`, `CloseHandle` and `GetLastError` with contracts. [CONTRACTS.md](winapi/CONTRACTS.md) has the source of each clause, and what no page says. |
| [`sum`](sum/src/main.rt) | The program. [`variants.sh`](sum/variants.sh) has false variants, and checks the seal that the next sections name. |

| Status | Meaning |
|---|---|
| 0 to 250 | The sum modulo 251 |
| 251 | The sum doesn't fit in 64 bits |
| 253 | A read failed |
| 254 | The file couldn't be opened |

The Meaning column is what the code is written to do. The next sections say how much of it is proved.

## What is proved

If the axioms hold:

- **`main` has no undefined behavior,** and if it returns, its status is one of those in the table. So it is never 252 or 255.
- **Each call meets its contract.** For example, no read asks for more bytes than the buffer has.
- **It uses only its own handle.** It reads and closes only a handle that `CreateFileW` gave it, never after it has closed it, and it doesn't close it twice. This rests on the seal below.
- **`add_all` is exact.** It gives `total` plus the sum of the bytes as a natural number, and `None` only if that is 2^64 or more. It always ends and never panics.
- **`status` is exact.** It gives the sum modulo 251, or 251 for a sum that didn't fit. It always ends and never panics.

## What is assumed

- **The contracts.** `winapi` has four. The verdict lists the three that the program calls, since it never calls `GetLastError`.
- **The seal of `open_file`.** The contracts speak of the right to use a handle, which the logic can't define. [CONTRACTS.md](winapi/CONTRACTS.md#the-right-to-use-a-handle) says why the proofs hold for its real meaning, which is an argument that AnTT doesn't check.
- **The backend,** which compiles the proved MIR. Its theorem is about Linux and about programs without foreign code.
- **The linker,** which writes the file for Windows and its table of imports.
- **The runtime,** which starts `main` and ends the process with its status.
- **Windows,** with each DLL and any other software that is in the process.

As in any verdict, the prover, AnTT and the logic are trusted too ([the threat model](../../../docs/THREAT_MODEL.md)).

## What is not said

- **That the status is the sum of the file.** A verdict doesn't see what foreign code reads, and no contract says what a file holds. So `main`'s contract would also hold of a program that always exits with 0.
- **That each block is added once.** `add_all` is exact for one block, but no contract says that `read_all` gives it every block.
- **That the status fits the failure.** `main`'s contract doesn't say when it gives 253 or 254.
- **That it ends.** A read may wait for ever, so neither `read_all` nor `main` is total. They can't claim never to panic either, since no contract of `winapi` does.
- **That the file is closed.** The program ignores a failed `CloseHandle`.

## How it was checked

No verdict exists for the target `x86_64-windows` yet, and the build files here have no rule for one. The proofs were checked on Linux, on a copy in which `extern "win64"` is `extern "C"` and the line `#![targets("x86_64-windows")]` is gone. There, both crates' theorems pass, the whole program gets a verdict with `winapi` as its axioms, and each variant is refused, one of them for opening `open_file`. That verdict's image had empty C functions in the place of Windows, and was never run. No test in this repository repeats any of this yet, `variants.sh` included.
