# A guide to Rattle

Rattle should feel familiar if you know Rust. Each value has a single owner, who can lend it to many readers with `&` or to one writer with `&mut`, and the language has structs, enums, pattern matching, generics, traits, closures and `async`.

The main difference is that Rattle asks for a proof wherever the type system can't show that code is safe. You can then use the same machinery to prove that your code is correct. Contracts and proofs are written in AnTT, a proof assistant similar to Agda or Lean, and we explain its syntax as we go. This guide covers the basics, and [the reference](REFERENCE.md) has the detailed rules and edge cases. To go from the download to your first proved function in fifteen minutes, read [Your first proof](FIRST-PROOF.md).

## Coming from Rust

`cargo-rattle new` and `cargo-rattle init` make a package that `cargo-rattle build`, `run`, `check`, `fmt` and `prove` work on. `cargo rattle` is the same program; it needs Cargo, and `cargo-rattle` does not.

To see how much of your own Rust project builds with Rattle before you port anything by hand, run `cargo rattle try` in its folder. It tries the project's `.rs` files in the Rust dialect on a copy, changes nothing in your project, and says how many functions the compiler made code for, what stops the others (grouped by cause, with a place of each), and which function is worth proving first. It says plainly what it can't get past: build scripts, macros of other crates, and crates from crates.io. The numbers say that the compiler made code for a function, not that it behaves as it does in rustc, and nothing is proved.

These are the places where a Rust programmer is surprised in the first hour:

| In Rust | In Rattle |
|---|---|
| `Cargo.toml` | `Rattle.json`. `cargo-rattle init` in a Cargo package adds one around your files, named after the folder. It does not read `Cargo.toml`, so the edition and the dependencies are not taken over. |
| A crate from crates.io | None can be used yet. Packages written in Rattle can: `cargo-rattle search NAME --index https://maraca.dev/rattle-index/` looks through those of [maraca](https://maraca.dev), a registry that other people run, and `cargo-rattle add NAME` with the same `--index` takes one. For a package in a folder there is `cargo-rattle add --path DIR`. Both forms of `add` also name the package's crate in the `deps` of yours in `Rattle.json`. |
| `cargo test` | `cargo-rattle test` runs the `#[test]` functions of a package, in `src/` and `tests/`. It tries inputs and proves nothing. `prove` covers the test functions in `src/` too (not those in `tests/`), so such a test has to keep the `requires` of what it calls. |
| Overflow and a bad index panic in a debug build | They do in every build with no proof, also with `--release`, but not in one by a Bazel rule with `proved = False`. `--unchecked` leaves the checks out of plain Rattle, which `new` writes, and then an overflow gives a wrong number and an index past the end reads or writes other memory. In plain Rattle, `prove` asks you to show that neither can happen, and the program that it makes has no such check. In the Rust dialect (`#![dialect(Rust)]` at the top of the file, or a `.rs` file) a proved program keeps them and may still panic. |
| `mem::transmute` between types of different sizes does not compile | It compiles, and a call of it stops the program with `SIGILL`; `prove` leaves a goal that it can't close by itself. A run without a proof checks no `transmute` that is only named, so `assert_eq_size!` enforces nothing there. `prove` refuses a `transmute` that is only named, whatever the sizes. |
| A panic prints `thread 'main' panicked at file:line` and exits with 101 | The program ends with `SIGILL`. A build with no proof, and the Rust dialect, print the message, mostly with the file, line and column. In plain Rattle, a proved program and one built with `--unchecked` print only the text of the library's panics, and nothing for `panic!`. |
| `==`, `&&`, `||`, `!`, `==>` in a contract | A contract is written in AnTT: `a ≡ b`, `×` for "and", `⊎` for "or", `¬` for "not", `→` for "implies". |

`v[i]` in a contract is `get_elem? v.now i ≡ Some x`, after `ghost { from native.List use get_elem? };` at the top of the file. `length v.now` is its length. For example, a binary search that promises that a position it returns holds the target:

```rattle
ghost { from native.List use get_elem? };

#[total]
fn binary_search(v: &[u32], target: u32) -> Option<usize>
    ensures found { (i : ℕ) → result ≡ Some i → (i < length v.now) × (get_elem? v.now i ≡ Some target) }
```

Its loop needs an invariant and a measure in `proofs/Invariants.antt`, which [the reference](REFERENCE.md#a-loop) shows for other loops.

## Setting up a crate

`cargo-rattle new NAME` writes a package with a `Rattle.json`, a `src/` and a `proofs/`. This section describes the other way, a crate in a Bazel module, which the rest of this guide and the test programs use. A crate keeps its code, specifications and proofs in separate folders. To learn what a crate promises, you only need to read its contracts, its `specs/`, the definitions that they import, and its Bazel file, since AnTT checks the proofs for you.

| Path | Contents |
|---|---|
| `src/` | The code and its contracts, in `.rt` files. Code without contracts can also use `.rs` files. |
| `specs/` | The definitions that contracts use, written in AnTT |
| `proofs/` | The proofs, also written in AnTT |
| `lemmas/` | Proofs that other crates can import |
| `BUILD.bazel` | A `rattle_library` or `rattle_binary` rule |

```
load("@rattle//bazel:rules.bzl", "rattle_binary")

rattle_binary(
    name = "program",
    deps = ["@rattle//library/std"],
)
```

The crate's name is defined in its Bazel file, and its root is `src/main.rt` or `src/lib.rt`. See [`tests/outside`](../tests/outside) for how to use Rattle from your own Bazel module. If the crate uses `thread_local!` or has a constant or static that calls into the library, like `AtomicUsize::new(0)`, add `const_eval = True` to its rule.

Building a crate also verifies it, including its [`#[test]` functions](../tests/runner/README.md), and the build fails unless every proof checks, apart from any modules that its Bazel file lists as unproved. A passing build prints nothing about its proofs except for any axioms, and `o3 = True` in a binary's rule gives you an optimized executable. A build verifies the whole crate again after each edit, so we have a few ways to iterate faster.

- **Incremental checking**: `bazel run //PACKAGE:NAME.dev` only rechecks what changed, and adding `-- --only PREFIX` narrows it to specific functions. You still need a normal build to verify the whole program.
- **Skipping proofs**: `proved = False` in a rule skips its proofs and its dependencies' proofs, and a verified crate can't depend on it. `rattle build --unproved` also skips proofs, works without Bazel, and supports `--incremental` and `--watch`. Both compile `n as u8` to keep the low 8 bits of `n`, as Rust does, where a proved build has you prove that `n` fits. `rattle build --unproved` also checks each index, sum, division and shift as the program runs, and panics with the file and line where Rust's debug build would; `--unchecked` leaves that out. A Bazel rule with `proved = False` doesn't check them. Rattle makes no guarantees for these builds, even for safe code.

## Starting without proofs

The easiest way to get started is the Rust dialect, which you get from `#![dialect(Rust)]` or a `.rs` file. In this dialect, overflows and out of bounds indices panic, floats can be NaN, and every type that you declare can be dropped. For example, Rattle proves [this function](../tests/first_programs/word_frequency/src/main.rt) safe without any contracts or handwritten proofs.

```rattle
fn normalize(word: &str) -> String {
    word.chars()
        .filter(|c| c.is_alphabetic())
        .collect::<String>()
        .to_lowercase()
}
```

This only shows that the program is safe, so it may still panic, run forever or print the wrong answer. The two dialects can call each other, and [the dialect's README](../tests/dialect/README.md) describes how it differs from Rust. The rest of this guide is about plain Rattle.

## Contracts

A contract states what a function assumes and what it guarantees.

```rattle
#[total]
pub fn max(x: u8, y: u8) -> u8
    ensures { result ≡ specs.larger x y }
{
    if x < y { y } else { x }
}
```

The text within a clause's braces is an AnTT proposition, and it never runs. AnTT applies functions without parentheses, so `specs.larger x y` is like `specs::larger(x, y)`, and this clause reads "the return value equals the larger of `x` and `y`". The compiler puts the following names in scope for each clause:

- **Arguments**: Each of the function's parameters is available under its own name.
- **The return value**: An `ensures` clause calls it `result`.
- **Your specifications**: `specs` is the crate's own AnTT library, from its `specs/` folder. Clauses can't call Rattle functions, so this is where you define the vocabulary for your contracts.
- **Your types and constants**: `types` has the AnTT definitions that the compiler generates for them, such as `types.LIMIT`.
- **A prelude**: [Common definitions](../compiler/proving/statements/README.md#the-prelude) for numbers, lists and logic are always available, and [`ghost { from .. use .. };`](REFERENCE.md#imports) imports more.

Clauses work with mathematical values, so a `u8` is a natural number and a `Vec` is a list. We write `≡` for equality, `×` for "and", `⊎` for "or" and `→` for "implies". Signed integers have type `ℤ` and their own operators, as in `x <ℤ pos 100`.

Here is `larger`, from the crate's [`specs/Lib.antt`](../tests/programs/separate/a/specs/Lib.antt).

```antt
from Prim.Native.Nat use ℕ
from native.Bool use ltb
from std.Bool use cond

abbrev pub larger : ℕ → ℕ → ℕ
larger x y = cond (ltb x y) y x
```

After the imports, the first line says that `larger` takes two natural numbers (`ℕ`) and returns one, and the second defines it as `if x < y { y } else { x }`. `abbrev` lets proofs see through the name to its definition. See AnTT's `docs/primer.md` to learn more.

A function's contract is made up of the following clauses and attributes.

| Syntax | Meaning |
|---|---|
| No contract | The function has no undefined behavior and does no IO except through its arguments or a static, but it may panic or never return. |
| `requires { P }` | Each verified caller must prove `P`. Nothing checks it at run time. |
| `ensures { Q }` | `Q` holds if the function returns. |
| `#[never_panics]` | The function doesn't panic. |
| `#[total]` | The function doesn't panic, and it terminates if no thread is starved. A system call may block, so total code does no IO. |
| `#[unconfined]` | The function may exit and do any IO, such as `println!`. |

You can set a default for the whole crate with `#![total]` or `#![never_panics]`, and `#[partial]` opts a function out of `#![total]`. Crates in the Rust dialect generally default to `#[unconfined]`, so they can do IO anywhere. A `main` that uses `println!` has to be unconfined, so it can't be total or have an `ensures`.

References need a way to talk about change. For a `&`, `x.now` is the value that it points to. For a `&mut`, `x.old` is the value before the call and `x.new` is the value when the borrow ends. So this contract says that the new vector is the old one with `value` appended.

```rattle
pub fn push(&mut self, value: T)
    ensures { self.new ≡ self.old ++ [ value ] }
```

A contract never rules out running out of stack, and only [a special limit](../compiler/proving/statements/README.md#what-a-call-may-do) rules out running out of heap. A generic function's contract assumes that the trait methods it calls behave too. [The reference](REFERENCE.md#contracts) has the other limits, including for threads, `async` and IO.

Contracts can also describe [IO](../tests/programs/cat/src/main.rt), [locks](../tests/programs/counter/src/main.rt) and [cancellation](../tests/programs/cancel/src/main.rt). See [the notation table](../library/core/README.md#reading-a-contract) for how to read these, and [the contract reference](../compiler/proving/statements/README.md) for the other clauses.

### Invariants and models

Types can have contracts too. An invariant is a fact that verified code keeps true for every value of a type, and a model is the mathematical value that stands for it in contracts.

```rattle
use std::marker::Model;

#[derive(Drop)]
pub struct Even {
    n: u8,
    ghost even: { n % 2 ≡ 0 },
}

impl Model for Even {
    ghost Value = { ℕ };
    ghost Even = { λ n. n };
}

impl Even {
    #[total]
    pub fn new() -> Even
        ensures { result ≡ 0 }
    {
        Even { n: 0 }
    }
}
```

- **The invariant**: `even` is a `ghost` field, so it only exists in proofs. Code that creates or modifies an `Even` has to prove it, and any code that has an `Even` can assume it.
- **The model**: `Value` says that contracts see an `Even` as a natural number, and the next line says how to compute that number from its field (`λ n. n` is like `|n| n`). This is why `new` can simply say `result ≡ 0`.

This example leaves two goals, which the default tactic in the next section proves.

Traits can have ghost members too, as shown in [the reference](REFERENCE.md#invariants-and-models).

## Proofs

For most safe code, the compiler handles the reasoning about memory and leaves you a list of goals, which are the facts that it needs you to prove. The build prints each open goal along with what is known at that point in the code. Our `max` function has one goal, that its return value meets the `ensures`, and here is [its proof](../tests/programs/separate/a/proofs/Lib.antt).

```antt
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

use Rattle.a.crate.needs as needs
from std.Logic use inl, inr

pub max {𝓁} : needs.max-needs {𝓁}
max = record { returns = λ known. elim known.if-x-y.branch [ inl way ↦ grind_qf | inr way ↦ grind_qf ] }
```

- **The goals**: The compiler generates a record type, `needs.max-needs`, with one field for each of `max`'s goals. A proof is a value of this type, so proving a function is like filling in a struct.
- **What is known**: `λ known. ..` is a closure, and its argument holds the facts that you can use. Here, `known.if-x-y.branch` says which way the `if` went.
- **The proof**: `elim` is like `match`, with one arm for each branch of the `if`. Each arm calls `grind_qf`, a tactic that searches for a proof using equalities and arithmetic.
- **Boilerplate**: Proof files like this one start with the same first two lines, and each proof passes along `{𝓁}`. The name after `mod` is `proofs` in `Lib.antt`, and usually the file's own name elsewhere. The `a` in `Rattle.a.crate.needs` is the crate's name.

When a goal is refused, the compiler looks for values that break it. If it finds some, it says them in your own names under the goal, as in `all that is known holds, and the goal fails, at v.now = [7, 9], result = 9`. If it finds none, the goal can still be false. `cargo rattle prove` repeats them under the place of the function. The values are a hint that the code is wrong there, or that an invariant or a `requires` is missing. `prove` does not run your code by itself. With `--run-values` it runs the function on the values, where it can, and says what came back: `I ran distance(0, 1), and it panics`. [The README of cargo-rattle](../../stack/cargo-rattle/README.md) has the details.

You can write `?` for any part of a proof that you haven't finished, and the build will print what it needs there. You can also set [a default tactic](../compiler/proving/derivation/README.md#answers) in `proofs/Lib.antt`, which tries every goal that you haven't proven yourself.

```antt
pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic
```

If several goals need the same fact, state it once in the function's body with `prove!`.

```rattle
let (left, right) = (a / 2, b / 2);
prove! { left + right < 256 };
left + right
```

This adds a goal named `prove`, and later goals can use it as `known.prove`. It never runs and isn't part of the function's contract.

To prove something about a loop, you give it an invariant, which is a fact that holds on every iteration. To prove that a loop or recursive function terminates, you give it a measure, which is a number that always decreases. Both go in [`proofs/Invariants.antt`](../tests/programs/vec/app/proofs/Invariants.antt), and the reference has [a full example](REFERENCE.md#a-loop).

For a simple loop, `cargo rattle prove --fill` can guess the invariant, and `cargo rattle strength` says whether the contract of a `pub fn` allows only one result (your first proof shows [`--fill`](FIRST-PROOF.md#5-a-loop-and-its-invariant) and [`strength`](FIRST-PROOF.md#4-a-contract-that-says-something)).

Code that uses raw pointers needs [a handwritten proof](BY_HAND.md) in separation logic, which is much more work. For now, this is also true of [some safe code](../compiler/proving/derivation/README.md#when-you-prove-by-hand).

### Axioms

An axiom is a fact that is assumed without proof, and proofs can't use any by default. If you need classical mathematics, you can allow excluded middle and choice in the crate's Bazel file.

```
rattle_library(name = "shapes", axioms = ["Prim.Axiom.lem", "Prim.Axiom.ac"])
```

Every crate that depends on this one has to list the same axioms. Verifying a program prints each axiom's name and type, and [the threat model](THREAT_MODEL.md) describes how axioms affect what you trust. A crate can't declare its own axioms, but it can use ones from an AnTT library, as in [this example](../tests/prover/axioms/classical/BUILD.bazel).

## The language

### Operators need proofs

In plain Rattle, a proved program doesn't check for overflows or out of bounds indices at run time. Instead, each of these operators creates a proof obligation. A build that skips the proofs with `rattle build --unproved` or `cargo rattle build` checks them as the program runs, but for the last two rows of the table: `n as u8` keeps the low bits, and float arithmetic may give NaN.

| You write | You prove |
|---|---|
| `a + b`, `a - b`, `a * b`, `-a` | It doesn't overflow. |
| `a / b`, `a % b` | `b` isn't zero and the quotient doesn't overflow. |
| `a << n`, `a >> n` | `n` isn't negative and is less than the number of bits in `a`. |
| `a[i]` | `i` is in bounds. |
| `&a[i..j]` | The range is in bounds and, for strings, falls on character boundaries. |
| `n as u8` | The number fits. A `usize` may have 32 bits, unless the crate has `#![targets("x86_64-linux")]`. |
| Arithmetic on `f32` or `f64` | The result isn't NaN. |

Use methods like `wrapping_add` if you want wrapping, and `std::num::MaybeNan<f64>` if you want to allow NaNs. Only the operators and `f64::sqrt` rule out NaNs, so methods like `mul_add` and `hypot` can still produce one in a verified program.

### Types are linear unless they implement `Drop`

Rattle has three kinds of types, which differ in what happens when a value goes out of scope.

- **Linear (the default)**: A value must be consumed exactly once, so letting it go out of scope is an error.
- `Drop`: These types are affine, like most Rust types, so a value may go out of scope. The compiler then drops it, which can optionally run your own destructor.
- `Copy`: A value may go out of scope too, and it can be duplicated freely with a `memcpy`. These types have no destructor.

Type parameters are also linear by default, so generic code that drops a `T` needs a `T: Drop` bound. For your own types, deriving `Drop` gives you Rust's usual behavior.

```rattle
#[derive(Drop)]
struct Pause {
    is_over: bool,
}
```

You can consume a linear value with a pattern that names all of its fields. Linearity doesn't rule out leaks, since safe code can still leave a value in a static or an `Rc` cycle.

To add a destructor, implement `fn drop(&mut self) { .. }`. The compiler drops each field after the destructor runs, so a type with a linear field can't implement `Drop`.

### Panics abort

There is no unwinding, so a panic kills the process with `SIGILL` without running any destructors. Most of the library's panics print a message to standard error, but `panic!` and `assert!` generally only do so in crates that use the Rust dialect. A build that proves nothing, such as `cargo rattle run`, prints them all, in plain Rattle too, mostly with the file and line (`--unchecked` leaves that out). A proved build of plain Rattle has no check of a sum or an index in your own code, since its proofs show that none can fail, but it may still panic elsewhere, say in an `unwrap()`. A stack overflow kills the process with `SIGTRAP`. On Linux a build with no proof usually prints a message first, but one with `--release` only if it calls C code.

### Where the library differs from Rust

A program that runs under both can see these:

- There is no unwinding (above), so `catch_unwind` never catches.
- Rust specializes some methods for some types, and Rattle doesn't. Collecting a vector's own items back doesn't keep its buffer, so `as_ptr()` and `capacity()` may differ, and `clone_from` doesn't reuse a capacity. `==` on two `Rc` or `Arc` calls `eq` even for one and the same allocation, and `Flatten` over one-item sources has a looser `size_hint()`.
- A vector of zero-sized values has a capacity of 0 where Rust gives `usize::MAX`, and it can't have 2^63 items or more: asking for that stops the program.
- Forgetting a `Splice` or a `Drain` leaves the vector empty.
- `StepBy::nth` steps one item at a time once `(n + 1) * step` is larger than a `usize`, so it takes too long.
- `Debug` prints less for some iterators, such as `ExtractIf { .. }`, and `join` asks a type's `Borrow` in another order than Rust does.
- An `impl Display` has to write `fmt` or `fmt_to`. One that writes neither, which rustc refuses, is accepted for now, and printing its value recurses until the stack ends.

### Monomorphization is optional

The compiler is free to compile a generic function just once and pass in its types' sizes and methods at run time, similar to Swift. It can also specialize the function for particular types, as Rust does, so monomorphization is just an optimization. Either way, the function is only verified once for every type that satisfies its bounds.

Since generic code may lay out its types at run time, it can abort if a type is too large, contains itself or nests too deeply. The default depth limit is 128, and you can change it with `--@rattle//bazel:max_type_depth`.

### Every type has a size

`str`, `[T]` and `dyn Trait` aren't types in Rattle. Instead, pointers like `&[T]` and `Box<dyn Trait>` are two-word library structs, and a generic item only accepts these arguments if it explicitly supports them. You can add `dyn` support to [your own pointer types](../tests/programs/owner/pointer/src/lib.rt).

### Threads

A plain `Mutex` doesn't need any proofs, but it may deadlock. To rule this out, use a `Mutex<T, Leveled>`, which gives each lock a numeric level. You then prove that your code takes locks from the highest level to the lowest and releases every guard. Rattle only proves a program free of deadlocks if its `main` is `#[total]`, which means that it can't read or write. Unlike in Rust, `lock()` and `join()` don't need an `unwrap()`.

Dropping a `JoinHandle` detaches its thread, and `Relaxed` atomics behave like acquires or releases.

### Pinning and async

Pinning is part of the language, so futures are polled through `&pin mut` references, and a field of a pinned value is also pinned if it's marked `pin`. `Pin<&mut T>` and `Pin<Box<T>>` are aliases for `&pin mut T` and `PinBox<T>`.

`async` blocks can have [the same clauses](../tests/programs/blocks/src/main.rt) as an `async fn`. `async` closures are more limited, since they can't have clauses or lend out their captures yet.

### SIMD

`Simd<T, N>` is a vector with `N` lanes, where `N` is a power of two up to 64. Its operators don't need proofs: integer lanes wrap, float lanes may become NaN, and integer division panics on a zero divisor. Contracts see a vector as the list of its lanes, and each operation specifies [what happens in a single lane](../library/core/specs/Numbers/Simd.antt).

### Other features

- **Trait laws**: A handwritten `PartialEq` or `Ord` impl has to prove that it's lawful, for example that its order is transitive. Its specification goes in `specs/Impls.antt` and its proofs go in `proofs/Impls.antt`.
- **Named impls**: A type can implement a trait in more than one way, since any crate can add [a named impl](../tests/programs/orders/README.md) such as `impl Ord for Point as ByX`.
- **Closure contracts**: Closures have contracts too, so calling an `F: Fn(u8)` means proving its `requires`. Add an `F: Unconditional` bound to only accept closures that can always be called.
- **Unsafe code**: `unsafe` marks the places where the borrow checker isn't enough, so we prove safety in the logic instead.
- **Inline assembly**: [An `asm fn`](../logic/assembly/README.md) contains machine code that is verified against its contract.
- **Borrow checking**: [The borrow checker](../compiler/borrowck/README.md) tracks loans separately along each path, so returning a borrow in one branch doesn't block the others.

See the READMEs for [`core`](../library/core/README.md) and [`std`](../library/std/README.md) to learn about the standard library.

## What is missing

- **Language features**: There is no `union`, `asm!` or `core::arch`. We also don't have procedural macros or build scripts. `cargo rattle` takes packages from an index and finds what they require, but this project runs no index of its own yet.
- **A full standard library**: The library has most of the usual types, but it lacks their rarer methods. Only a build with no proof can start a process (`std::process::Command`). `os::linux` only has some system calls, and it doesn't have `mmap` or `io_uring`. There is no `env::set_var` or `env::remove_var`, since what is proved about `env::var` says that the variables stay as the program got them: give a child its variables with `Command::env`, and pass another setting on as a value.
- **Library contracts**: All but a few modules of the library are proven safe, but most of it doesn't have functional contracts yet. For example, you can't prove anything that depends on what some iterators yield.
  The default tactic of a new package turns `count`, `sum`, `product`, `max`, `min` and `collect` into facts about the list: it is the rule set `with_iterators`, which is `auto` with the laws of iterators. For `max` and `min` of integers, the facts are that the result is an item and that no item is beyond it. A sum of your own in `specs/` that is a fold, as `total = foldl (λ so_far x. so_far + x) 0` is, needs nothing more. For `any`, `all`, `position`, `find` and `filter(..).count()`, the claim names the test that the closure makes, and `proofs/` names the lemma: [these proofs](../library/std/tests/iterators/claimed/proofs/Lib.antt) have one of each. A sum defined by recursion adds from the right and `sum` from the left, so prove once that they agree, as this `proofs/Lib.antt` does for a crate `tally` whose `specs.total` is `total [] = 0` and `total (x ∷ rest) = x + total rest`:

  ```antt
  from Rattle.alloc.specs.Lemmas.Collecting use with_iterators
  from Rattle.core.specs.Traits.Iterator.Accumulate use plus
  from Rattle.tally.specs use total
  from Prim.Native.Nat use ℕ, ◌+◌
  from std.List use List, [], foldl, ◌∷◌
  from std.Path use ◌≡◌, ◌∙◌

  pub total-folded : (start : ℕ) (xs : List ℕ) → foldl plus start xs ≡ start + total xs
  total-folded start [] = omega
  total-folded start (x ∷ xs) = total-folded (plus start x) xs ∙ omega

  pub ruleset default_tactic = (with_iterators, total-folded)
  ```
- **Verified FFI**: Calling [a foreign function](../compiler/backend/abi/ffi/README.md#with-a-verdict) takes its contract as an axiom, and no theorem covers the resulting executable. A program that foreign code calls into needs `proved = False`. [Calling a proved Rattle function from Rust](RUST.md) shows the incremental step that works today, with its limits stated.
- **Complete proof generation**: The compiler can't generate proofs for [some safe code](../compiler/proving/proof-terms/README.md#what-is-unsupported), and for some valid functions it generates a proof that doesn't check. Very large functions and crates can also exceed AnTT's step limit.
- **Compile-time checks for generic types**: A type that is too large, nests too deeply or contains itself may compile and then abort at run time, even in a verified program.
- **Debug information**: Executables have function names. `rattle build --unproved -g` adds unwind tables for code that isn't optimized, and line tables with one line for each function ([Debugging](DEBUGGING.md)); a proved build refuses `-g`. An inlined function shows up under its caller's name in profiles and debuggers.
- **Windows**: The compiler runs on Windows, and builds programs for it, only as an unproved preview. Every release has a package for it. [Rattle on Windows](windows.md) says how, and what does not work.
- **macOS.** The [Apple silicon preview](macos.md) builds whole programs. No theorem covers the ARM64 executable.

[The reference](REFERENCE.md#other-rules) lists the smaller restrictions.
