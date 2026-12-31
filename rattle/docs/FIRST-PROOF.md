# Your first proof in Rattle

This page takes you from the download to a function that the compiler has proved, in about fifteen minutes. You need to know a little Rust. You do not need to have seen a proof.

This page is for Rattle: you prove a Rust-like function with the compiler. To learn AnTT, the proof language, with no compiler, see [Your first proof in AnTT](../../antt/docs/first-proof.md).

A normal compiler checks that your code is well formed. Rattle can also check that your code does what you say it does, for every input and not only the ones you tried. You say it in a contract, a promise written above the function. Rattle's checker reads the code and the contract, and either proves the promise or says what it could not show.

But for the `curl` line and the section on Windows, each command and each output below was run on a clean Ubuntu 24.04 with no network. Your paths and times will differ. A line that is only `...` means that lines were left out here. Links lead to files of the repository on GitHub, and not into the download.

## What you need

- Linux on an x86-64 processor with AVX2, Bash and Python 3.11 or later. An installed Ubuntu 24.04 has Bash and Python 3.12. Its container image has no Python: run `apt update && apt install -y python3` there first.
- 4 GB of free disk: 0.3 GB to download and 3.5 GB unpacked. The one option that checks everything again, `--recheck` in the section [What a yes says](#what-a-yes-says), needs 10 GB more.
- No Rust and no Cargo. The quick way below needs `curl`. If you unpack by hand, `tar` needs `xz`. If you have Cargo, `cargo rattle` works as written below. If you do not, write `cargo-rattle` for it. It is the same program.

On Windows you can compile and run Rattle, and prove with a package that has a proof kit. [The last section](#on-windows) says what such a proof covers.

## 1. Install Rattle

The quick way is one line. It downloads the release, checks its sha256, unpacks it in `~/.rattle` and puts it on your `PATH` in new terminals. It needs no root. Run the second line in the terminal that you have open, so that it finds Rattle too:

```console
$ curl -fsSL https://rattlefoundation.org/install.sh | sh
$ . ~/.rattle/env
$ cargo-rattle --version
```

If it stops with a message about Python, install Python 3.11 or later (on Ubuntu 24.04, `sudo apt install python3`) and run it again. With that done, go on at [section 2](#2-make-a-program-and-run-it). The rest of this section does by hand what the script does, and you can skip it.

### By hand

Download `rattle-x86_64-linux.tar.xz` from the [release page](https://github.com/rattle-foundation/rattle/releases/tag/v0.1.0) of Rattle 0.1.0, together with `SHA256SUMS`. That file lists the sha256 checksum of the archive. Compute yours and compare the two:

```console
$ sha256sum rattle-x86_64-linux.tar.xz
<sha256>  rattle-x86_64-linux.tar.xz
```

If the numbers differ, stop and download again. Unpack the archive. It is 3.5 GB when unpacked, so unpacking and checking take a few minutes, and the check prints nothing until it is done. It holds the compiler, the standard library and the proof kit, which are the proofs that the compiler's own library needs. A second file inside, `SHA256SUMS`, lists the checksum of every file. Check them, then put the folder on your `PATH`:

```console
$ tar -xf rattle-x86_64-linux.tar.xz
$ cd rattle-x86_64-linux
$ sha256sum --check --quiet SHA256SUMS
$ export PATH="$PWD:$PATH"
$ cd ..
```

If `tar` says that it cannot run `xz`, install `xz-utils` (on Fedora, `xz`) and run the first line again, or unpack with `python3 -m tarfile -e rattle-x86_64-linux.tar.xz .` instead.

The check prints nothing when every file is whole. That check shows that you got the files that were published. It does not show who made them. Trust the release page for that.

The folder holds the compiler `rattle`, its standard library `std/`, the proof kit `prove/` and the program `cargo-rattle`. Leave its other files where they are: `cargo-rattle` reads some of them. The `export` lasts as long as this terminal. In a new terminal, run it again.

## 2. Make a program and run it

Without Cargo, leave out the space: where this page says `cargo rattle new hello`, type `cargo-rattle new hello`. It is the same program, in every command. The installer does not install Cargo, so after it you most likely have to type `cargo-rattle`: `cargo rattle` answers `cargo: command not found`.

```console
$ cargo rattle new hello
     Created binary (application) `hello` package
       Wrote AGENTS.md, CLAUDE.md, GEMINI.md for coding agents (`--no-agents` leaves them out)
$ cd hello
$ cargo rattle run
   Compiling hello v0.1.0 (/home/you/hello)
    Finished `dev` profile target(s) in 0.21s
note: nothing was proved, so the program comes with no guarantee.
...
     Running `target/debug/hello`
Hello, Rattle! Twice 21 is 42.
```

`run` builds the program and starts it. It says that it proved nothing. Look at the file that `new` wrote:

```console
$ cat src/main.rt
// `requires` and `ensures` are the contract of `double`: `cargo rattle prove` proves it for every
// input, for x86-64 Linux. `cargo rattle build` proves nothing, and says so.
#[total]
fn double(x: u8) -> u8
    requires { x < 128 }
    ensures { result ≡ x + x }
{
    x + x
}

// `main` prints, so it needs `#[unconfined]`: it may do output, and no contract speaks for it.
#[unconfined]
fn main() {
    println!("Hello, Rattle! Twice 21 is {}.", double(21));
}

// `cargo rattle test` runs this. A test tries one input; the contract speaks for all of them.
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn doubles() {
        assert_eq!(double(21), 42);
    }
}
```

This is Rust with two additions. The contract of `double` has two clauses:

- `requires { x < 128 }` is what a caller must make true. The function may assume it.
- `ensures { result ≡ x + x }` is what the function promises. `result` is the return value, and `≡` means "equals". The braces hold a statement in AnTT, the language that Rattle's checker uses. It never runs.

`#[total]` says that `double` never panics and always returns, unless the stack runs out, which no proof rules out. `#[unconfined]` on `main` is explained in the next section.

## 3. Prove it

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving hello v0.1.0 (.)
     Proving the program `hello` as a whole
      Proved `hello` (5 steps, 4.0s) for x86_64-linux
        Made the proved program target/prove/bin/hello
note: this proof is for no features (another feature set is another program).
note: this rests on this compiler's own checker, which is not itself verified, and on the logic and the standard library's proofs, which are taken from the proof kit, which was checked when it was made. It says that the code meets its contracts (`requires`, `ensures`, and specs/ if there is one), and nothing about whether they say enough: read them.
note: `prove` ran no tests, and this package has 1 `#[test]` function: a test that fails need not stop a proof. Run them with `cargo rattle test`.
note: 1 `#[unconfined]` function; `cargo rattle status` lists it
$ target/prove/bin/hello
Hello, Rattle! Twice 21 is 42.
```

`Proved` appears only when every step ran and passed. The note that starts `this rests on` is important, and the section [What a yes says](#what-a-yes-says) comes back to it.

`new` wrote two things for this, and `prove` needs both:

- `proofs/Lib.antt` holds a comment and one line, `pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic`. It turns on the default tactic: a program that tries to prove every goal of your contracts. Without it, you answer each goal by hand in `proofs/`.
- `#[unconfined]` above `main`. A function without a mark may not do input or output, and `println!` writes to the screen. `#[unconfined]` says that a function may do IO. A `main` that is marked so can promise nothing, so this one has no contract.

To see what the checker says without them, take them away: move `proofs/Lib.antt` aside and delete the `#[unconfined]` line. `prove` then stops with three errors. Here they are, shortened:

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving hello v0.1.0 (.)
summary: src/main.rt:8: `double` has goals, and no default tactic tried them.
help: put the line that this message names into proofs/Lib.antt. See https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/FIRST-PROOF.md#the-summary-line
error: `double` has goals that proofs/ doesn't answer
 --> src/main.rt:4:1
  |
4 | fn double(x: u8) -> u8
  | ^
      this-call : ThisCall
      args : { x : ℕ; }
      requires : ⟦x < 128⟧ where x = args.x
      ranges : { x : args.x < (2 ^ 8); }
    goal overflow_add-result, line 8 : (args.x + args.x) < (2 ^ 8)
    goal returns, line 8 : ⟦result ≡ x + x⟧ where x = args.x, result = args.x + args.x
    to have the default tactic try every goal, put this line in proofs/Lib.antt:
      pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic
    or answer each goal in proofs/, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod proofs ⦃this_target : ThisTarget⦄ where
      from Rattle.hello.crate.needs use double-overflow_add-result-goal
      pub double-overflow_add-result {𝓁} : double-overflow_add-result-goal {𝓁}
      -- A tactic sees inside an `unfoldable` spec only with the line `unfolding NAME` here.
      double-overflow_add-result known = grind_qf

error: `tests-doubles` has goals that proofs/ doesn't answer
  --> src/main.rt:22:5
   |
22 |     fn doubles() {
   |     ^
      this-call : ThisCall
    goal assert_eq!double-requires, line 23 : ⟦x < 128⟧ where x = 21
...

error: the function around this uses `std::fmt::printing::output::impl-Arguments::begin`, which may do any IO
  --> src/main.rt:13:5
   |
13 |     println!("Hello, Rattle! Twice 21 is {}.", double(21));
   |     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    mark the function `#[unconfined]`

found 3 errors
help: make proofs/Lib.antt with the line `pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic`
...
help: put `#[unconfined]` above the function that the error names (a package from `cargo rattle new` marks `main` so): it may then print, and no contract speaks for it
open: 3 goals not proved (each is above, with the facts that it may use):
  src/main.rt:8  double-overflow_add-result : (args.x + args.x) < (2 ^ 8)
  src/main.rt:8  double-returns : ⟦result ≡ x + x⟧ where x = args.x, result = args.x + args.x
  src/main.rt:23  tests-doubles-assert_eq!double-requires : ⟦x < 128⟧ where x = 21
also: src/main.rt:13: the function around this uses `std::fmt::printing::output::impl-Arguments::begin`, which may do any IO
error: the proof of `hello` with its tests failed, so nothing is proved
help: change the code, its contract or proofs/, then run `cargo rattle prove` again
```

That is a refusal, and the normal answer to a package that lacks something. Read the first error. The lines of symbols in it (`ThisCall`, `⟦ ⟧`, `κ` and so on) are the checker's notes of what it knows. You can skip them for now.

- `double has goals that proofs/ doesn't answer` says where the checker stopped. A goal is a fact that must be true for your code to be correct. The checker finds the goals by reading the code. You or a tactic have to prove them.
- `this-call`, `args`, `requires` and `ranges` are what the checker already knows at that point. The checker knows that `x` is below 128 because of your `requires`, and that it is below 2^8 because it is a `u8`.
- `goal overflow_add-result` asks whether `x + x` fits in a `u8`. A build with no proof checks this too, but only as the program runs and for the numbers that it meets. The `requires` is there for this goal: `x` is below 128, so `x + x` is below 256.
- `goal returns` asks whether the result is `x + x`. That is the `ensures` clause.
- `proofs/ doesn't answer` means that the folder `proofs/` holds no proof of these goals.
- The next lines tell you what to do. The easy way is the default tactic, and its line is printed. The lines after `or answer each goal` show how to prove a goal by hand. You do not need them on this page.

The second error is about the test `doubles`: `prove` checks your package's tests in `src/` too, and `assert_eq!` there asks for the `requires` of `double`. The third error is the one about `main`, and `cargo rattle` adds `help:` lines that say what to do. Put both back before you go on.

## 4. A contract that says something

The contract of `double` says what the code says, so it proves little. A good contract says what you want, and not how the code does it. Here is a function that returns the number halfway between two numbers. Start a new package:

```console
$ cd ..
$ cargo rattle new mid
     Created binary (application) `mid` package
       Wrote AGENTS.md, CLAUDE.md, GEMINI.md for coding agents (`--no-agents` leaves them out)
$ cd mid
```

Put this in `src/main.rt`, in place of what `new` wrote (`proofs/Lib.antt` stays as `new` wrote it):

<!-- file: src/main.rt -->
```rattle
/// The number halfway between `a` and `b`.
#[total]
fn midpoint(a: u32, b: u32) -> u32
    requires { a ≤ b }
    ensures lower { a ≤ result }
    ensures upper { result ≤ b }
{
    (a + b) / 2
}

#[unconfined]
fn main() {
    println!("{}", midpoint(10, 20));
    println!("{}", midpoint(0, 100));
    println!("{}", midpoint(7, 8));
    println!("{}", midpoint(4_000_000_000, 4_000_000_100));
}
```

The contract says: if `a ≤ b`, the result is not below `a` and not above `b`. The names `lower` and `upper` label the two clauses, so that a goal can be named after its clause. Run the program:

```console
$ cargo rattle run
   Compiling mid v0.1.0 (/home/you/mid)
    Finished `dev` profile target(s) in 0.21s
note: nothing was proved, so the program comes with no guarantee.
...
     Running `target/debug/mid`
15
50
7
panicked at src/main.rt:8:6:
attempt to add with overflow
error: process didn't exit successfully: `target/debug/mid` (signal: 4, SIGILL)
note: a Rattle program stops with an illegal instruction when it panics: the lines above, from `panicked` on, say why, and mostly where. If there are none, it ended without a word, as `std::process::abort` does
```

Three of the four answers are right, and they are the three that you would think of first. The fourth never comes: the sum `a + b` is more than 2^32. A build with no proof checks each index, sum, division and shift as the program runs, so it stopped here. A test with small numbers never gets there.

`cargo rattle prove` refuses this program, as the next step shows. Now let the checker look at all inputs:

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving mid v0.1.0 (.)
summary: src/main.rt:8: `midpoint`: the proof did not show that a `+` stays in range.
help: a `requires` may need to bound the values. See https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/FIRST-PROOF.md#the-summary-line
error: `midpoint` has goals that its tactic doesn't prove
 --> src/main.rt:3:1
  |
3 | fn midpoint(a: u32, b: u32) -> u32
  | ^
    values at this goal: in `midpoint` (src/main.rt:8), "`+` stays in range" does not follow. a = 2147483648, b = 2147483648 fit everything that is known here, and the claim `(a + b) < (2 ^ 32)` is false for them ((2147483648 + 2147483648) < (2 ^ 32)). Either the code is wrong there, or an invariant or a `requires` is missing.
      this-call : ThisCall
      args : { a : ℕ; b : ℕ; }
      requires : ⟦a ≤ b⟧ where a = args.a, b = args.b
      ranges : { a : args.a < (2 ^ 32); b : args.b < (2 ^ 32); }
    goal overflow_add-result, line 8 : (args.a + args.b) < (2 ^ 32)
      -- all that is known holds, and the goal fails, at a = 2147483648, b = 2147483648
      -- change the statement, or bring in a hypothesis that rules out the values shown — `grind_qf`: the goal does not follow.
      -- Take `known.args.a` = `2147483648`, `known.args.b` = `2147483648`: the hypotheses hold, and the goal fails, since `Prim.Native.Nat.◌<◌ (Prim.Native.Nat.◌+◌ known.args.a known.args.b) (Prim.Native.Nat.◌^◌ 2 32)`
      -- does not hold
    if a goal is false, fix the code, its contract or an invariant
    otherwise answer each goal in proofs/, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod proofs ⦃this_target : ThisTarget⦄ where
      from Rattle.mid.crate.needs use midpoint-overflow_add-result-goal
      pub midpoint-overflow_add-result {𝓁} : midpoint-overflow_add-result-goal {𝓁}
      -- A tactic sees inside an `unfoldable` spec only with the line `unfolding NAME` here.
      midpoint-overflow_add-result known = grind_qf

found 1 error
help: a goal that starts `overflow_` or `in_bounds-` asks you to show that this sum, product or index stays in range: bound the arguments in a `requires`, or put `#![dialect(Rust)]` at the top of src/main.rt, where no proof of them is asked (they panic at run time, as they do in every build that is not `--unchecked`)
open: 1 goal not proved (each is above, with the facts that it may use):
  src/main.rt:8  midpoint-overflow_add-result : (args.a + args.b) < (2 ^ 32)
      fails at a = 2147483648, b = 2147483648
error: the proof of `mid` failed, so nothing is proved
help: change the code, its contract or proofs/, then run `cargo rattle prove` again
```

Line by line:

- `summary:` and `help:` say in plain words what the first error says and what to try ([more](#the-summary-line)). The message below them is the checker's own.
- `has goals that its tactic doesn't prove` is different from the message in section 3. There the checker had no tactic. Now the tactic ran, and it could not prove a goal. (The first `prove` on a machine can be slower than the later ones.)
- `values at this goal` is the short answer, in the names of your code: with `a` and `b` both 2147483648, the sum does not fit. The lines below it are the long one.
- `requires` and `ranges` are what is known: `a ≤ b`, and both numbers are below 2^32 because they are `u32`.
- A goal is named after its place in the code. The goal `overflow_add-result` is the addition in the return value. The goals of your `ensures` clauses are named `returns-clause-lower` and `returns-clause-upper`, after their labels.
- `goal overflow_add-result, line 8` is the open goal: `a + b` must be below 2^32. The sum of two `u32` can be larger, so the checker asks for a proof that it is not.
- `all that is known holds, and the goal fails, at a = 2147483648, b = 2147483648` is where `values at this goal` comes from. Here it is a counterexample. Take `a` and `b` as 2147483648. All that you know holds, and the goal does not. The code is wrong for these numbers. The lines under it say the same in the checker's own names.
- `if a goal is false, fix the code, its contract or an invariant` is the advice for this case. The lines after it are for the other case, when the goal is true and the tactic is too weak.

The checker did not need your test. It found the numbers itself. Fix the code, so that the sum is never formed. Since `a ≤ b`, the difference `b - a` cannot go below zero:

<!-- replace: src/main.rt :: (a + b) / 2 => a + (b - a) / 2 -->
```rattle
    a + (b - a) / 2
```

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving mid v0.1.0 (.)
     Proving the program `mid` as a whole
      Proved `mid` (5 steps, 4.4s) for x86_64-linux
...
        Made the proved program target/prove/bin/mid
note: this proof is for no features (another feature set is another program).
note: this rests on this compiler's own checker, which is not itself verified, and on the logic and the standard library's proofs, which are taken from the proof kit, which was checked when it was made. It says that the code meets its contracts (`requires`, `ensures`, and specs/ if there is one), and nothing about whether they say enough: read them.
note: 1 `#[unconfined]` function; `cargo rattle status` lists it
$ target/prove/bin/mid
15
50
7
4000000050
```

The four answers are right now. The proof covers all the inputs that `requires` allows, not only these four.

A proof says that the code keeps its contract. It does not say whether the contract says enough. `cargo rattle strength` asks that of each `pub fn`: does the contract allow only one result for each input? It asks no function without `pub`, so write `pub fn midpoint` in place of `fn midpoint`, and ask:

```console
$ cargo rattle strength
    Checking the proof kit of /home/you/rattle-x86_64-linux
      Asking 1 public function of mid
loose  midpoint  mid:src/main.rt:3
       a = 0, b = 1
       keeps the contract: result = 1
       keeps it too:       result = 0

0 fixed, 1 loose (0 on purpose), 0 open, in 7.0s.
fixed: the contract allows one outcome for each input. It doesn't say that it is the right one.
       An outcome is the result and what is left in `&mut` arguments, as clauses see them.
loose: two outcomes keep the contract; the compiler checked both. open: neither was shown.
Nothing here says that the code keeps its contract: that is `cargo rattle prove`.
```

`loose` means that two results keep the contract. For `a = 0` and `b = 1` the contract allows 0 and also 1. That is fine here, since no whole number lies between them. But for 0 and 100 it also allows 0, and every other number from `a` to `b`. If you want only the middle, say so in one more `ensures`.

## 5. A loop and its invariant

A loop runs a number of times that the checker does not know. To prove something about the state after it, the checker needs a fact that is true at every turn: the loop invariant. You write it. Here is a function that counts the readings above a limit.

Start a new package. The contract needs a word, `above`, that is not in Rust. `above` is written in AnTT in `specs/Lib.antt`. It says what the answer is, by cases: an empty list has none above the limit, and otherwise the first number counts as 1 if it is above the limit, plus the count of the rest.

```console
$ cd ..
$ cargo rattle new spikes
     Created binary (application) `spikes` package
       Wrote AGENTS.md, CLAUDE.md, GEMINI.md for coding agents (`--no-agents` leaves them out)
$ cd spikes
$ mkdir specs
```

<!-- file: specs/Lib.antt -->
```antt
from Prim.Native.Nat use ℕ
from RattleGenerated.Prelude use List, [], ◌∷◌, ◌+◌
from native.Bool use ltb
from std.Bool use cond

abbrev pub above : ℕ → List ℕ → ℕ
above _ [] = 0
above limit (x ∷ rest) = cond (ltb limit x) 1 0 + above limit rest
```

The `from ... use` lines say where each name comes from: `ℕ` is the natural numbers, `List` and `∷` are lists, and `cond` is an `if`. An AnTT file imports nothing by itself, so copy these lines into each file. `abbrev pub` makes the definition visible to the checker, so that it can unfold it.

<!-- file: src/main.rt -->
```rattle
#[total]
fn count_above(readings: &[u32], limit: u32) -> usize
    ensures { result ≡ specs.above limit readings.now }
{
    let mut count = 0;
    for &x in readings {
        if x > limit {
            count += 1;
        }
    }
    count
}

#[unconfined]
fn main() {
    let readings = [3, 9, 4, 12, 7];
    println!("{} readings are above 5.", count_above(&readings, 5));
}
```

`proofs/Lib.antt` is the one that `new` wrote.

Prove it before you write any invariant. The output is long, so only its main lines are here:

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving spikes v0.1.0 (.)
summary: src/main.rt:8: `count_above`: the proof did not show that a `+` stays in range.
help: a `requires` may need to bound the values. See https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/FIRST-PROOF.md#the-summary-line
error: `count_above` has goals that its tactic doesn't prove
 --> src/main.rt:2:1
  |
2 | fn count_above(readings: &[u32], limit: u32) -> usize
  | ^
...
    given loop-x : count_above-loop-x → Type κ
...
      -- each loop's invariant is ⊤ until Invariants.antt gives these
...
    goal overflow_add-count, line 8 : (loop-x.count + 1) < (address_space target)
...
      -- all that is known holds, and the goal fails, at limit = 0, now.count = 4294967295, now.x-iterator = [1], in-Some.field-0.now = 1, next.result = Some({ now: 1 }), usize::BITS = 32
...
    goal returns, line 11 : ⟦result ≡ specs.above limit readings.now⟧ where readings = args.readings, limit = args.limit, result = loop-x.count
...
      -- all that is known holds, and the goal fails, at readings.now = [], limit = 0, now.count = 1, now.x-iterator = [], next.result = None, borrow-next.new = [], usize::BITS = 32
...
    give those in proofs/Invariants.antt, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod invariants ⦃this_target : ThisTarget⦄ where
      from Rattle.spikes.crate.given use count_above-given
      abbrev pub count_above {𝓁} : count_above-given {𝓁, _}
      count_above = record { loop-x = ..; }
...
found 1 error
open: 2 goals not proved (each is above, with the facts that it may use):
  src/main.rt:8  count_above-overflow_add-count : (loop-x.count + 1) < (address_space target)
      fails at limit = 0, now.count = 4294967295, now.x-iterator = [1], in-Some.field-0.now = 1, next.result = Some({ now: 1 }), usize::BITS = 32
  src/main.rt:11  count_above-returns : ⟦result ≡ specs.above limit readings.now⟧ where readings = args.readings, limit = args.limit, result = loop-x.count
      fails at readings.now = [], limit = 0, now.count = 1, now.x-iterator = [], next.result = None, borrow-next.new = [], usize::BITS = 32
help: `count_above` has a loop with no invariant (`x`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo rattle prove --fill`, which guesses some and writes them only if all is then proved
error: the proof of `spikes` failed, so nothing is proved
help: change the code, its contract or proofs/, then run `cargo rattle prove` again
```

These are open goals. The `...` above also hides one line for each of them, which is worth reading first. It gives values at which the goal does not follow from what the checker knows:

```text
    values at this goal: in `count_above` (src/main.rt:8), "`+` stays in range" does not follow. limit = 0, now.count = 4294967295, now.x-iterator = [1], then in-Some.field-0.now = 1, next.result = Some({ now: 1 }), usize::BITS = 32 fit everything that is known here. Either the code is wrong there, or an invariant or a `requires` is missing.
```

The list after `open:` at the end gives the same values, as `fails at`. A `count` of 4294967295 is the largest `usize` of a 32-bit machine. Nothing that the checker knows rules it out yet, so `count + 1` might not fit.

- `each loop's invariant is ⊤ until Invariants.antt gives these` says that the checker knows nothing about the loop yet. `⊤` is the statement that is always true, so it says nothing.
- `goal overflow_add-count` asks whether `count + 1` fits. With no invariant, `count` could be anything.
- `goal returns` asks whether the count after the loop is the one that the contract names. The loop is a black box for the checker, so it cannot say.
- The lines after `give those in proofs/Invariants.antt` show the shape of the file to write. The invariant goes where `..` is.

The loop is named `loop-x`, after its variable `x`. The invariant is a function of `now`, the state at the start of a turn. It reads the variables of the function through it:

- `now.count` is the count so far, and `now.limit` is the limit.
- `now.readings` is the reference to the readings, and `.now` after it is the list that it points to. So `now.readings.now` is the whole list.
- `now.x-iterator` is the list of readings that the loop has not seen yet.

The fact that is true at every turn is this: what was counted so far, plus what the rest will add, is the answer for the whole list. And the count plus the readings left never exceeds the length, so `count` cannot overflow. Write it down:

<!-- file: proofs/Invariants.antt -->
```antt
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.spikes.crate.given use count_above-given
from Rattle.spikes.specs use above
from Prim.Native.Nat use ℕ, ◌+◌, ◌-◌, ◌≤◌
from native.List use length
from std.Path use ◌≡◌

abbrev pub count_above {𝓁} : count_above-given {𝓁, _}
count_above = record {
  loop-x = λ now. (now.count + above now.limit now.x-iterator ≡ above now.limit now.readings.now) × (now.count + length now.x-iterator ≤ length now.readings.now);
}
```

You can copy this file as it is. In short:

- `abbrev pub count_above ... = record { loop-x = ... }` gives the invariant of the loop `loop-x` in the function `count_above`.
- `λ now. ...` is a closure, like `|now| ...` in Rust. It takes the state and returns the statement.
- `×` means "and". The first statement is the fact above. The second one is the bound on `count`.
- `above limit x` reads like a function call without parentheses. `≡` is "equals", and `ℕ` and `length` are the natural numbers and the length of a list.
- `mod invariants ⦃this_target : ThisTarget⦄ where` and `{𝓁}` are fixed boilerplate. Every such file starts and goes on the same way.

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving spikes v0.1.0 (.)
     Proving the program `spikes` as a whole
      Proved `spikes` (5 steps, 6.2s) for x86_64-linux
        Made the proved program target/prove/bin/spikes
note: this proof is for no features (another feature set is another program).
note: this rests on this compiler's own checker, which is not itself verified, and on the logic and the standard library's proofs, which are taken from the proof kit, which was checked when it was made. It says that the code meets its contracts (`requires`, `ensures`, and specs/ if there is one), and nothing about whether they say enough: read them.
note: 1 `#[unconfined]` function; `cargo rattle status` lists it
$ target/prove/bin/spikes
3 readings are above 5.
```

The same tactic proves every goal now, because the invariant gave it the fact that it needed.

You can also let `cargo rattle prove --fill` guess the invariant. Take yours away and ask:

```console
$ rm proofs/Invariants.antt
$ cargo rattle prove --fill
...
error: `count_above` has goals that its tactic doesn't prove
...
note: --fill found a guess after 8 trial runs
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving spikes v0.1.0 (.)
     Proving the program `spikes` as a whole
      Proved `spikes` (5 steps, 7.7s) for x86_64-linux
...
        Made the proved program target/prove/bin/spikes
...
note: --fill wrote proofs/Invariants.antt and proofs/Lib.antt; they are yours to read and keep
```

The first errors are those of the run without an invariant. `--fill` then tries guesses, and the last proof is the ordinary one, so a wrong guess cannot get a yes. It wrote the invariant to `proofs/Invariants.antt` and added what it needs to the `proofs/Lib.antt` that `new` made. It does not find a proof for every loop. Then write the invariant yourself, as above.

## What a yes says

Read the last `note` of a proof again. A `Proved` says that the code meets its contracts. It does not say that the contracts say enough. A contract that promises little is easy to meet. Try this in the package `mid`, which is proved. Promise only the upper bound, and return `a`:

```console
$ cd ../mid
```

<!-- file: src/main.rt -->
```rattle
/// The number halfway between `a` and `b`.
#[total]
fn midpoint(a: u32, b: u32) -> u32
    requires { a ≤ b }
    ensures upper { result ≤ b }
{
    a
}

#[unconfined]
fn main() {
    println!("{}", midpoint(10, 20));
    println!("{}", midpoint(0, 100));
    println!("{}", midpoint(7, 8));
    println!("{}", midpoint(4_000_000_000, 4_000_000_100));
}
```

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving mid v0.1.0 (.)
     Proving the program `mid` as a whole
      Proved `mid` (5 steps, 4.4s) for x86_64-linux
...
        Made the proved program target/prove/bin/mid
note: this proof is for no features (another feature set is another program).
note: this rests on this compiler's own checker, which is not itself verified, and on the logic and the standard library's proofs, which are taken from the proof kit, which was checked when it was made. It says that the code meets its contracts (`requires`, `ensures`, and specs/ if there is one), and nothing about whether they say enough: read them.
note: 1 `#[unconfined]` function; `cargo rattle status` lists it
$ target/prove/bin/mid
10
0
7
4000000000
```

`midpoint` now returns `a`, which is not the middle, and the checker says yes. It gives no warning that the contract promises little. The contract only asked for something not above `b`. So after every yes, read the contracts, since the proof is only as good as they are. A good test is to break the code on purpose and check that the proof refuses it, as in section 4.

The yes also rests on things that the checker cannot check about itself:

- The compiler's own checker, which is not itself verified.
- The proofs of the logic and of the standard library. This package carries them as files that were made when it was built. The first `prove` checks every one against its list of checksums. A later one looks only whether the file system says that a file changed since (`cargo rattle prove --check-kit` reads them all again). That shows that the files are whole, and not who made them.
- To trust none of the prebuilt proofs, run `cargo rattle prove --recheck`. It checks the logic and the standard library again from their texts, which come from this package too. That takes about 4 minutes on 16 cores, and much longer on fewer (about 18 minutes on 4). It prints a line for each step. It needs up to 10 GB of disk in `target/`.

`cargo rattle prove` does not cover everything yet. [Its README](../../stack/cargo-rattle/README.md#prove-a-package) lists what it does not support yet.

## Contracts, when you come from Rust

A clause (`requires`, `ensures`) is not Rust. It is AnTT, the language of the proofs. Where `prove` refuses a line, it often prints the line to try in its place.

| In Rust | In a clause |
|---|---|
| `a == b`, `a != b`, `a <= b`, `a >= b` | `a ≡ b`, `a ≢ b`, `a ≤ b`, `a ≥ b` |
| `p && q`, `p \|\| q` | `p × q`, `p ⊎ q` |
| signed numbers: `a <= b`, `a < b` | `a ≤ℤ b`, `a <ℤ b` |
| `match r { Ok(d) => d < 10, Err(_) => true }` | `elim r [ Ok d ↦ d < 10 \| Err e ↦ ⊤ ]` |
| `self.value`, where the method takes `&mut self` | `self.old.value` before the call, `self.new.value` after it |
| `State::Done` | `types.Done` |
| `v[i]`, `v.len()` | `get_elem? v.now i ≡ Some x`, `length v.now` |
| `map[&k]` | `lookup map.now (eqb k) ≡ Some v`, after `ghost { from Rattle.std.specs.Collections.Hashed use lookup };` |

A clause cannot call a Rust method: it uses the library's words on what a value holds.

Some things `prove` does not do by itself yet:

- **A loop.** It seldom finds what stays true from one turn to the next. You give that, the invariant, as in section 5; `cargo rattle prove --fill` guesses a few shapes. For a loop that stops when a number reaches 0, say what never becomes 0, as `0 < now.a + now.b` for the greatest common divisor (there `prove` proposes this line).
- **What a whole loop computes**, as a power by squaring or a test for a palindrome, needs an invariant and, as a rule, lemmas of your own.
- **A map after `entry(..)`** may need the rule set `with_maps`: `pub from Rattle.std.specs.Lemmas.Lookups use with_maps as default_tactic` in `proofs/Lib.antt`.
- **`==` on a `String` or a `Vec`** (also `!=`, `assert_eq!` and a derived `==`): for `fn same(a: &String, b: &String) -> bool ensures { result ≡ true → a.now ≡ b.now } { a == b }` the default tactic does not show the clause until its rules include `with_lists`, and `prove` prints the lines for `proofs/Lib.antt`.

## When a proof does not go through

1. Read the [`summary:` line](#the-summary-line), if there is one, then the first `error:` line and the `goal` lines under it. Each goal names a line of your code and says what must be true there.
2. Look for a line that says that the goal fails, with numbers after it. If there is one, the goal is false for those numbers. Your code or your contract is wrong, as in section 4. Fix it.
3. A goal about a loop, such as `loop-x-preserved`, says that the invariant does not stay true after a turn of the loop. Either the body or the invariant is wrong. There may be no numbers. A test may not show it either: if section 5 counted `x >= limit`, the program would still print `3` for those readings, since none of them is 5, and only the proof refuses it.
4. If the goal is true and the checker cannot see it, give it a fact. For a loop, that is the invariant, as in section 5. For a function that you call, that is its `ensures`, since a caller never sees a body. For a number that must be in range, that is a `requires`.
5. Do not make a contract weaker to get a yes, unless it still says what you want. A weak contract proves, and proves little.
6. Make the case smaller. Remove code until one goal is left. If you are still stuck, [the Rattle skill](../../skills/rattle/SKILL.md) lists the usual errors and how to read them, and [the guide](GUIDE.md#proofs) explains goals and answers. You can also open an issue with the output.

### The `summary:` line

For the errors that are common, `cargo rattle check`, `build`, `run` and `prove` print two lines of their own above the compiler's message: `summary:` says in plain words what the first error says, and `help:` says what to try. Where `help:` says "may", it is a guess. The message below them is complete and is the one that counts. An error that they don't know gets no summary, and `--message-format json` has none.

Where goals are left open, `prove` lists them again at the end, above its `error:` line, and where a proof by hand has an error it says what that proof had to show.

| The summary says | What to do |
|---|---|
| a `+`, `-`, `*`, index, divisor or `as` was not shown to be in range | Bound the values in a `requires`, as in section 4, or fix the code. The line that starts `values at this goal` gives numbers for which it fails, if there are some. |
| a loop has no invariant or no measure | Write it in `proofs/Invariants.antt`, as in section 5. |
| an invariant does not hold at the start or after a turn | Make it say what is true at every turn, or fix the body. |
| a `requires` does not hold at a call, or an `ensures` was not shown | A caller sees only the contract of the function that it calls, never its body. Strengthen that `ensures` or the caller's `requires`, or fix the code. |
| an `unwrap`, `assert!`, `panic!` or `unreachable!` | A `#[total]` function never panics: rule the case out with a `requires`, or handle it. |
| a function calls one that may run forever or panic | Mark the function that is called `#[total]`, or remove the mark of the caller. |
| a statement is expected, and there is a `bool` | A clause holds a statement: `ensures { result ≡ true }`, not `ensures { result }`. |
| a value behind a `&mut` | `x.old` is its value on entry, `x.new` its value on return. |
| a contract written as an attribute, or after `where` | Write `requires { .. }` and `ensures { .. }` between the signature and the body. |
| `invariant`, `xs.len()` or `forall` | The loop invariant goes into `proofs/Invariants.antt`; a length is `length xs.now`; "for all i" is `(i : ℕ) → ..`. |

## On Windows

The Windows package compiles and runs Rattle programs. There is no model of Windows yet, so the compiler refuses every proof step for that target, and an `.exe` comes with no guarantee.

If the package has a folder `prove`, which comes from [a separate download](windows.md#cargo-rattle-prove-on-windows), `cargo-rattle prove` works there as in the sections above. (In a Command Prompt write `del proofs\Invariants.antt` for `rm proofs/Invariants.antt`.) What it proves is the program for x86-64 Linux, and it [says so each time](windows.md#cargo-rattle-prove-on-windows). So the proved program that it makes, `target/prove/bin/mid` in section 4, doesn't run on Windows. `cargo-rattle run` makes one that does, and no proof covers that one. Without that folder, use Linux for proofs.

In one report the Linux package of Preview 4 worked inside WSL 2, on Windows 11 with Ubuntu 24.04.

Unpack `rattle-x86_64-windows.zip`. Open a Command Prompt in the unpacked folder. Save this program as `double.rt`, in the same folder and as UTF-8 text. It is the program of section 2, shortened:

<!-- file: double.rt -->
```rattle
#[total]
fn double(x: u8) -> u8
    requires { x < 128 }
    ensures { result ≡ x + x }
{
    x + x
}

fn main() {
    println!("Hello, Rattle! Twice 21 is {}.", double(21));
}
```

Build it and run it:

```
build.cmd double.rt double.exe
double.exe
```

`cargo-rattle`, with `new`, `run` and `test`, works on Windows too. It needs Python 3.11 or later, which `build.cmd` does not: the package's `README.md` says how to get it and how to put the folder on your `PATH`.

`build.cmd` prints the compiler command that it runs, then a note that nothing was proved. The program prints `Hello, Rattle! Twice 21 is 42.` `build.cmd` checks no contract. The [Windows page](windows.md) says what else works and what does not.

The programs in [`examples/programs`](../examples/programs/README.md) test, run and build on Windows too. `cargo rattle prove` there needs a proof kit, and it proves the program for Linux, not the one for Windows.

## Where to go next

- [Ten small proofs](../examples/learn/README.md) are the next ten steps: each is a package that proves, with one idea, one change that makes it fail, and one exercise.
- [Loops and lists, proved from start to end](LOOP-PROOFS.md): a list in order, a prefix, a count in a map, a sort, a repeat found with a set, a search after a sort, a list turned around, an average, and a count of bits.
- [The guide](GUIDE.md) explains contracts, models, proofs and the language, in order.
- [The reference](REFERENCE.md) has the full rules, including [a loop](REFERENCE.md#a-loop) like section 5.
- [Lesson 4 of Justin Leitgeb’s independent book *Proofs All the Way Down*](https://proofsallthewaydown.com/lesson04.html) builds on section 5. Try writing the loop invariant yourself, then compare your work with the solution.
- [The `rattle` skill](../../skills/rattle/SKILL.md) is a dense guide to writing proofs, for you and for a coding assistant.
- [What a verdict claims](THREAT_MODEL.md) says what a proof of a whole program rests on.
- [The `cargo rattle` README](../../stack/cargo-rattle/README.md) lists every command.
- [`rattle/tests/programs`](../tests/programs) has many small proved programs to read and copy.
