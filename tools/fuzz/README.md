# tools/fuzz: look for miscompilations with random programs

`generate.py` writes a small program from a seed. `run.py` builds it with rustc (overflow checks on) and with a Rattle
compiler, runs both, and compares what they print and how they end.

    python3 tools/fuzz/run.py --rattle PACKAGE/build.sh --seeds 50 --o3-every 10
    python tools\fuzz\run.py --rattle %USERPROFILE%\.rattle\current\build.cmd --seeds 50 --o3-every 10
    python3 tools/fuzz/generate.py 17                                    the program of seed 17
    python3 -m unittest discover -s tools/fuzz -p 'test_*.py'            no Rattle compiler needed

It needs Python 3.11 or newer, rustc, and a Rattle package. Builds run one at a time. `--o3-every N` also builds every Nth seed
with `-O3`, which takes much longer than the default build.

## What a run says

| Word | Meaning |
|---|---|
| `same` | same output, same end |
| `differs` | a miscompilation, or a difference that nobody has written down yet |
| `crashed` | the compiler failed without refusing the program |
| `refused` | Rattle says no to a program that rustc accepts. A gap in the dialect, counted apart |
| `slow` | a build passed `--build-timeout` |
| `generator` | rustc refused the program: a fault of `generate.py` |

A seed that is not `same` is kept in `fuzz-out/seed-N/`: `p.rt`, `p.rs` and `report.txt`. The same seed gives the same program
as long as `generate.py` is unchanged, so keep the files, not only the number.

Exit status: `0` no difference, `1` a difference or a crash, `2` the run cannot be trusted (`generator`, `slow`, or nothing
compared).

## The one difference that is expected

A panic ends a rustc program with status 101 and a Rattle program with `SIGILL` on Linux or `0xC000001D` on Windows
([REFERENCE.md](../../rattle/docs/REFERENCE.md#a-panic-aborts)). `run.py` takes these as equal when both report the same
message at the same line. It does not compare the column.

## What the programs have

Integers from 8 to 64 bits, with the wrapping, checked, saturating and overflowing methods, bit operations, shifts and `as`;
`if`, `match` (ranges, `|`, guards), `for`, `while`, `loop` with a value, labeled `break` and `continue`, `return`; arrays,
`Vec`, structs, enums, and calls that pass structs by value and by `&mut`. About one seed in five may panic.

Not yet: traits, closures, generics, floats, 128-bit and pointer-sized integers, references kept in variables, `String`,
slices, heap types other than `Vec`, `Drop`, threads. Nothing shrinks a failing program, and Rattle's interpreter is not
compared.
