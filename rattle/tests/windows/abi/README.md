# Windows calling convention check

Programs that Rattle makes for Windows call Windows and are called back by it. If one of their functions fails to give back a register that Windows expects, misaligns the stack or skips the shadow space, a program fails far from the cause. This check finds that. The rules are Microsoft's: <https://learn.microsoft.com/en-us/cpp/build/x64-calling-convention>.

| Part | What it does |
|---|---|
| `dll/abi_harness.rs` | A small DLL (hand-written assembly in a `no_std` Rust file, built with `rustc`). `abi_call` fills RBX, RBP, RDI, RSI, R12 to R15 and XMM6 to XMM15 (all 128 bits) with known values, sets the direction flag clear, calls a function as Windows would (aligned stack, 32 bytes of shadow space, two more arguments on the stack), then compares those registers, RSP, the direction flag and the kept bits of MXCSR. `abi_hook_install` replaces every slot of the program's import table with a thunk that counts the call and checks that RSP is 8 more than a multiple of 16 on entry to the callee. |
| `src/callee.rt` | Windows calling Rattle: `extern "win64"` functions with many locals, floats, mixed arguments, six arguments, a call to Windows, a call back from inside Windows (`EnumSystemLocalesEx`), a frame of over 5,000 bytes, a 16-byte result and a 16-byte argument. Each is called 200 times through `abi_call`, and each but `leaf` (which calls nothing) calls out with the stack checked. |
| `src/callout.rt` | Rattle calling out, from frames of five shapes (odd and even word counts, odd array sizes), on the first thread and on a spawned one, with 4 to 9 integer arguments (an odd number on the stack makes the caller pad), floats in XMM0 and XMM1, and floats kept live across calls that change every volatile register. |
| `src/planted.rt` | The check has to be able to fail. 23 callees that each break one thing (each of the 8 general registers, XMM6 to XMM15, the upper half of XMM6 only, the direction flag, RSP, MXCSR), one that breaks nothing, a call out with the stack 8 off, and a caller with no shadow space. Each must be reported exactly, and the clean one not at all. |

Both code generators are tested: every program is built with `--baseline` and with `-O3`.

## Run it

On Windows x86-64, with a nightly `rustc` for `x86_64-pc-windows-msvc` and the Rattle package for Windows unpacked:

    check.cmd C:\path\to\rattle-x86_64-windows

It builds the DLL and the six programs, runs them, and compares what they print with `expected.txt` (`SAME as expected.txt`, exit code 0). `callee.exe used` also tells which registers the program's own code really changed, so you can see what the check covers (not compared: it differs between the code generators).

## What it does not cover

Calls from Rattle's own runtime into Windows are watched (they go through the same import table), but their shadow space is only checked where a callee reads a stack argument. The x87 control word is not checked. Rattle code is only exercised through the adapters of `extern "win64"` functions, and no program here makes Windows start a thread of its own.
