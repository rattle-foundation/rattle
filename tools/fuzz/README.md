# tools/fuzz: look for miscompilations with random programs

`generate.py` writes a small program from a seed. `run.py` builds it with rustc (overflow checks on) and with a Rattle
compiler, runs both, and compares what they print and how they end.

    python3 tools/fuzz/run.py --rattle PACKAGE/build.sh --seeds 50 --o3-every 10 --baseline-every 5
    python tools\fuzz\run.py --rattle %USERPROFILE%\.rattle\current\build.cmd --seeds 50 --o3-every 10
    python3 tools/fuzz/generate.py 17                                    the program of seed 17
    python3 tools/fuzz/generate.py 17 floats,slices                       only these groups of constructs
    python3 -m unittest discover -s tools/fuzz -p 'test_*.py'            no Rattle compiler needed

It needs Python 3.12 or newer, rustc, and a Rattle package. Builds run one at a time. Every seed is built as a plain (dev)
build, called `default` in the output. `--baseline-every N` also builds every Nth seed with `--baseline`, `--o3-every N` with
`-O3` and `--whole-program-every N` with `-O3 --whole-program`; the last two take much longer than the default build.

## Comparing the interpreter

Preview 3 for Linux has `rattle mir` and `rattle interpret`. Its standard library contains the interfaces and compiled bodies,
but no MIR. Use the `rattle/` sources at the **commit shown by the package's `rattle --version`**. Make a fresh directory of
library MIR once for that package, then pass it to either runner.

    python3 tools/fuzz/mir.py --rattle PACKAGE/build.sh --sources MATCHING_CHECKOUT/rattle --out library-mir
    python3 tools/fuzz/run.py --rattle PACKAGE/build.sh --seeds 50 --interp-every 1 --std-mir library-mir
    python3 tools/fuzz/night.py --rattle PACKAGE/build.sh --out night --interp-every 3 --std-mir library-mir

`--interp-every N` adds the first seed and every Nth seed after it, even across chunks. Zero (the default) skips interpretation.
The runner requires the compiler beside the build script and all seven library `.rtm` files. Without `--std-mir` it looks for
them in the package's `std` directory. The sources must match the package even if a different revision happens to compile.

The `interp` row compares rustc with the same program lowered with checks and Rust casts. The interpreter prints the program's
output and writes its outcome separately. A successful command can still report a nonzero program exit or a panic. A user abort
must match the rustc panic below. An unavailable system call counts as `refused`, a timeout or exhausted step budget as `slow`,
and a fault, deadlock, missing or unknown outcome, or failed interpreter command as `crashed`. The private night keeps the report.

## What a run says

| Word | Meaning |
|---|---|
| `same` | same output, same end |
| `differs` | different output or end, including a compiled program that hangs when rustc's finishes |
| `crashed` | the compiler failed without refusing the program |
| `refused` | Rattle says no to a program that rustc accepts. A gap in the dialect, counted apart |
| `slow` | either build timed out, the reference program timed out, or the interpreter ran out of time or steps |
| `generator` | rustc refused the program or the reference program ended abnormally |

Output is compared byte for byte, so a difference only in the line endings counts as `differs`. When no line differs, the
report names the first byte that does, rather than a line that neither program printed.

A seed that is not `same` is kept in `fuzz-out/seed-N/`: `p.rt`, `p.rs` and `report.txt`. The same seed gives the same program
as long as `generate.py` is unchanged, so keep the files, not only the number.

Exit status: `0` no difference, `1` a difference or a crash, `2` the run cannot be trusted (`generator`, `slow`, or nothing
compared).

## The one difference that is expected

A panic ends a rustc program with status 101 and a Rattle program with `SIGILL` on Linux or `0xC000001D` on Windows
([REFERENCE.md](../../rattle/docs/REFERENCE.md#a-panic-aborts)). `run.py` takes these as equal when both report the same
message at the same line. It does not compare the column. The report of a panic in 128-bit arithmetic names no place
(`panicked: attempt to add with overflow`); `run.py` takes that as the same panic when the message is the same, and counts it.

## What the programs have

The base: integers from 8 to 64 bits, with the wrapping, checked, saturating and overflowing methods, bit operations, shifts and
`as`; `if`, `match` (ranges, `|`, guards), `for`, `while`, `loop` with a value, labeled `break` and `continue`, `return`; arrays,
`Vec`, structs, enums, and calls that pass structs by value and by `&mut`. About one seed in five may panic.

On top of it come groups of constructs. A seed takes each group by chance (half of the seeds have it), so a construct that Rattle
refuses spoils only the seeds that have it. `--features a,b` limits a run to those groups (`none` for the base alone); with the
same list a seed gives the same program again. `generate.py` has the list, `FEATURES`.

| Group | What it adds |
|---|---|
| `ints` | `u128`, `i128`, `usize`, `isize` |
| `intops` | `leading_zeros`, `swap_bytes`, `from_be_bytes`, `abs_diff`, euclidean division, `checked_pow`, shifts with `checked_` and `overflowing_`, `signum`, `try_from`, `From`, `clamp`, `cmp`, `div_ceil`, `ilog` |
| `floats` | `f32` and `f64`: `+ - * / %`, `sqrt`, rounding, `mul_add`, `from_bits`, comparisons, casts both ways; literals with more digits than the type holds; a NaN is made one value before `to_bits`; printed as bits and with `{}`, `{:?}`, `{:.3}`, `{:e}` |
| `refs` | references in variables (`let r = &mut x`), reborrows, `mem::swap` and `replace`, `get_mut`, `split_at_mut` |
| `slices` | `&v[lo..hi]` and `&mut`, slice patterns (`[a, .., b]`, `[x, rest @ ..]`), array patterns, sorting, rotating, filling, chunks and windows |
| `strings` | `String`, `&str`, `char` (also not ASCII), the `str` methods, `parse`, `match` on a string |
| `fmt` | width, fill, alignment, sign, `#`, `x`, `o`, `b`, `e` on integers; `{:?}` and `{:#?}` of arrays, tuples, `Option`, ranges, `Rc`, `RefCell`, derived `Debug` |
| `closures` | iterator chains with closures, closures that change what they capture, `move`, functions that take or return closures |
| `traits` | generics, associated types and consts, default methods, operators, derived `Ord` and `Hash`, a user `Iterator` |
| `dyn` | `Box<dyn Trait>`, supertraits, `Rc`, `Weak`, `RefCell`, `Cell` |
| `drop` | `Drop` with the order of the drops in scopes, temporaries, moves, `match`, loops and `return` (never in a seed that may panic: Rattle aborts on a panic, rustc unwinds) |
| `order` | the order in which operands, arguments and fields are evaluated, shadowing |
| `consts` | `const`, `const fn`, `static`, const generics, wrapping arithmetic in constants |
| `atomics` | the atomic integers with every operation |
| `collections` | `HashMap` (read in sorted order), `BTreeMap`, `VecDeque`, `BinaryHeap`, sets, big sorts that must be stable |
| `unsafe` | raw pointers, `ptr::copy`, unaligned reads and writes, `alloc`, `MaybeUninit`, `Vec::set_len` |
| `layout` | `size_of`, `align_of` and `offset_of!` of `repr(C)` types, `repr(u8)` enums, `transmute` |
| `patterns` | enums with payloads of many shapes, and matches with nested patterns, `x @ 1..=5`, or-patterns, ranges, guards, a tuple of scrutinees, binding by reference |
| `abi` | functions with up to 14 parameters (integers to 128 bits, floats, arrays, tuples, structs, `Option`, `Result`, `&mut`) and results of those shapes, called directly, through a function pointer and a closure, and recursion with big values |
| `kernels` | loops of 20 to 700 rounds that an optimizer works on: division and remainder by constants of every integer type (powers of two, one off a power of two, primes, the largest values), wrapping induction variables, 128-bit multiplication and division, modular powers, sieves, three sorts, 4 by 4 matrices, prefix sums, bit counting, float iterations and casts |
| `counted` | iterator chains over arrays and `Vec`s (`map`, `filter`, `zip`, `scan`, `flat_map`, `map_while`, `step_by`, `take_while` and others, with fourteen kinds of end) whose closures with an effect count when they run, and the program prints the counts, so that the order and the number of calls show |
| `captures` | closures that capture a variable or one field of a struct, with `move` or by reference, called twice, with the other fields printed beside |
| `shifts` | `<<` and `>>` at the edge of the width (`BITS - 1`, `BITS`, more), the right operand of every integer type, `wrapping_`, `checked_` and `overflowing_` shifts, `rotate_`, shifts of `MIN` and of negative numbers, `<<=` and `>>=`; in a seed that may panic also the shift that panics |
| `casts` | `as` between every pair of integer widths (twelve targets at once, chains of three, the edge values `MAX`, `MIN` and a half of them), integers to `f32` and `f64` (bits and `{:e}`), floats to integers at the edges (`255.5`, `65536.0`, `4294967296.0`, NaN, infinities, `1e30`), `f64` to `f32`, `u8` to `char`, `char` to integers, `bool` to integers |
| `tryops` | the `?` operator: `Result` with `From` for the error, `Option`, `TryFromIntError`, `Box<dyn Error>`, `?` in loops and closures, `collect` into `Result` and `Option`, `sum` and `try_fold` over `Option` |
| `flow` | `let ... else`, `while let` over a stack, `if let ... else if let`, `matches!` with guards, labeled blocks that `break` with a value, `loop` with `break value` and `continue`, labeled `continue` between loops, ranges that end at the last value of the type (`..=u8::MAX`, `.rev()`, `.step_by()`) |
| `exits` | `std::process::exit` with a status of its own (once in a program that does not panic), and in a seed that may panic: `assert!`, `assert_eq!`, `assert_ne!` with and without a message, `unreachable!`, `todo!`, `unimplemented!`, `panic!`, `unwrap` and `expect` on `None` and `Err`, an index and a slice out of range, `Vec::remove`, `RefCell`, a cut inside a UTF-8 character, division by zero |
| `recenums` | `enum RTree<T>` (a search tree) and `RLst<T>` behind `Box`, recursion over them with `match`, `insert` that moves the tree, `depth`, a `fold` through `&dyn Fn`, and an expression tree `RExp` evaluated with `?` and `checked_` operations |
| `wheres` | generic functions with `where` clauses (`I: IntoIterator<Item = T>`, `F: Fn(T) -> T`), a trait with an associated type and a `where Self: Sized` function, `impl<T> ... where` blocks, calls with a turbofish |
| `implargs` | `impl Trait` in argument position (`impl Fn`, `impl Into`, `&impl RDescribe`, `impl Iterator`) and as a result (`impl Fn`, `impl FnMut` that keeps its state, `impl Iterator`) |
| `updates` | struct update syntax: `..Default::default()`, `..base.clone()`, `..base` that moves fields and leaves the others usable, nested updates, updates in a loop |
| `threads` | `thread::spawn` and `join` in a fixed order, `thread::scope` over chunks, `Arc<Mutex>` and `AtomicU64` with threads that are joined before the value is read, `mpsc::channel` with a producer that is joined first, `thread::Builder` with a name |
| `niches` | Pass nested `Option<NonZero…>`s through calls, `replace` and `take`. Print the difference between `None`, `Some(None)` and a present integer, without assuming a layout. |
| `macros` | `macro_rules!` with an `ident` and a repetition of `expr` arguments. The caller and the macro bind the same name. A weighted sum shows which binding each argument sees and whether each expression stays one operand. |
| `cleanup` | Move two fields out of a tuple and build another tuple with two `?` expressions. Run both early exits and the successful path. Each destructor prints the id of its value, including the fields left behind. |
| `places` | Change the index on the right of `+=`. With two integers the right side comes first. With a borrowed integer or a generic `AddAssign` bound the place comes first, even when the type argument is the same integer. Print every call to `IndexMut` and the final array. |
| `async` | Poll a pinned future by hand. Cancel it before polling, at each suspension and finally let it finish. Compare writes through a borrow, the return value and the order in which a capture and a local are dropped. |

The groups after `captures` draw separately: with these groups left out (`generate(seed, BASE_FEATURES)`) a seed
makes the program that it made before they were added (`test_fuzz.py`, `BEFORE_THE_EDGE_GROUPS`). A program may end with any status from 0 to 127 (`process::exit`);
`run.py` compares the status, the output, and for a panic its message and its line.

## Planted faults, a smaller program, a night

To measure the planted faults over the same seed budget as a night, use `first_seed` and `seeds` from its `result.json`.
For example, for a budget of 4096 programs starting at zero, run

    python3 tools/fuzz/plant.py --start 0 --seeds 4096

This replays the ordinary mix of groups. For each fault it reports the first seed that exposes it or `missed`, then the total.
The command skips unchanged sources and stops looking for a fault once caught. It builds a clean program and each applicable
rewrite separately with rustc, sharing the clean run within a seed. Only different stdout, exit status or panic line or message
counts. A failed build, timeout or abnormal termination stops the measurement. The score measures the generator against simulated
faults. It says nothing about how many faults a Rattle release has.

- `plant.py` covers shifts, casts, `?`, ranges, exit codes, panic messages, recursion, generics, returned closures, struct updates,
  threads and the outer tag of a nested `Option`. Two macro faults capture the caller's name or turn
  `b * (a + n)` into `b * a + n`. Two cleanup faults lose a temporary on early return or swap the
  destruction order of two operands. Two async faults drop a capture too soon or lose a write on resumption.
  Two assignment faults select a place too early or too late. The other nine faults narrow an `f64` initializer, capture a value late,
  omit a destructor, swap the operands of
  a tuple match, reverse evaluation order, ignore a slice offset, cut a string at a zero byte, truncate a constant and lose a
  store through a reborrow. `test_fuzz.py` also runs each fault with only its group enabled and checks the base and every
  other group separately for accidental matches.
- `reduce.py` makes a program that differs small: whole items and statements first, then the insides of the blocks that stay, until
  nothing more goes (at most `--max-builds` builds, `--max-minutes` minutes). A candidate counts only if rustc builds it and Rattle
  differs in the same kind of way (output, exit status, panic or a compiled program that hangs).
  Use `python3 tools/fuzz/reduce.py --rattle BUILD --file fuzz-out/seed-N/p.rs --level=-O3`
  (with `=`: argparse takes a bare `-O3` for an option). For an interpreter difference use `--level=interp --std-mir library-mir`
  with the same package and library MIR as the run. Each candidate gets fresh program MIR and an interpreter outcome of its own.
  A refusal, build timeout, interpreter timeout or interpreter crash does not count as a difference.
- `night.py` is for a machine of our own. It starts far above the seeds of `nightly-fuzz.yml`, builds every program plain,
  every second with `-O3` and every fourth also with `-O3 --whole-program`. It checks each chunk of eight seeds against
  `run.py`'s final table. A seed without a reference result skips its scheduled builds and interpretation.
  A `generator` result alone does not spoil a chunk with a compiled comparison. A timeout on rustc's side (`rustc slow`) does.
  A difference or crash gives status `1`, even if a later chunk fails. Otherwise incomplete or inconsistent results,
  a chunk without a compiled comparison, a `slow` result, or a whole night with interpretation requested but no interpreter
  comparison give `2`. Only `same` and `differs` count as comparisons. `summary.md` and `result.json` count complete
  chunks and say what went wrong. A new run replaces those two summaries but appends its output to `log.txt`,
  starting with the date, first seed and directory for that run.
- The private night tries to reduce the first three seeds with differences, one level per seed, with `--reduce-minutes`
  minutes each. `summary.md` gives the commands to repeat the attempts (on Windows, in PowerShell). In `found/seed-N/`,
  `reduce.txt` holds the log and `reduced/` holds `p.rs` and `p.rt` on success. If `found/` already exists, the night
  leaves it alone and uses a fresh `found-…/` directory. `result.json` names the directory in `found` and lists successful
  reductions in `reduced`. Nothing files an issue or uploads the programs.
- The public night is `nightly-fuzz.yml` (`tools/ci/free_night.py`): it builds every program plain, every fourth with `-O3` and every eighth
  also with `-O3 --whole-program`, on Linux and Windows. Each Linux shard makes the seven library MIR files once, within its 50 minutes,
  from `prove/source` in the same release as the compiler, not from the checkout,
  and compares the interpreter with rustc on the first seed and every eighth seed after it. A refusal is counted separately. Missing MIR,
  a timeout, or a Linux shard without an interpreter comparison makes the night red. Only `result.json` goes into an artifact. The public
  summary gives counts and seed ranges, never a program, its output or the compiler's diagnostics. We investigate differences privately
  because a wrong translation can also touch a proved program.

Not yet: unions (Rattle refuses them), integer overflow in constants that rustc rejects, anything that reads a file or the clock,
`let` chains, panics inside threads, trait objects with generics and `where` clauses together.
