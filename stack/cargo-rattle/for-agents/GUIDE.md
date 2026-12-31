# Writing and proving Rattle with cargo rattle

In Rattle you write functions much as in Rust, state what each one guarantees, and a prover checks it for every input. The contracts and proofs are not Rust and not Lean: a contract is written in AnTT, a proof language with Agda-like syntax, inside `requires { .. }` and `ensures { .. }`. `cargo rattle prove` either proves for every input that the code meets its contracts, or says what it could not show. This page is for a coding agent that has never seen Rattle. Every example on it is proved by a test, and every command on it was run.

Where there is no Cargo, as after the installer on Windows, write `cargo-rattle` for `cargo rattle`: it is the same program.

## A package

```text
Rattle.json            names the package; the crate has the package's name, with `-` as `_`
src/lib.rt             the code and its contracts (src/main.rt for a program)
specs/Lib.antt         functions that contracts use (written in AnTT)
proofs/Lib.antt        the default tactic, lemmas, and answers to single goals
proofs/Invariants.antt the invariant of each loop
```

`cargo rattle new NAME --lib` writes `Rattle.json`, `src/lib.rt` (an example function that proves) and `proofs/Lib.antt`. Write your own over `src/lib.rt`, and make `specs/` and `proofs/Invariants.antt` when you need them.

## The loop

1. Write the code, the contract and what the contract uses.
2. `cargo rattle check` reads the Rust half and its types in under a second. It checks no contract, and its last line says so. `cargo rattle watch` does the same at every save and keeps three answers apart: `check` (the code reads), `run` and `test` (with `--run`, `--test`), and `proof`, which says `PROVED` only when `cargo rattle prove` proved these very files, and otherwise `NOT PROVED` and why.
3. `cargo rattle prove` checks everything and takes a few seconds. For long output run `cargo rattle prove 2>&1 | head -80`. It prints `Proved` only if every contract holds, and then exits with status 0.
4. The output names each open goal, the facts you may use, and the text to paste. Copy names from it and never guess one. When a tactic found values at which a goal fails, `prove` says them in one line, with your own names (`a`, `balance.old`). The values only fit what is known at that point: that is a hint that the code, an invariant or a `requires` is missing something, and not a counterexample, because a weak invariant gives values that the program never reaches. `prove` does not run your code. With `--run-values` it runs the function on the values, where it can, and says what came back: use it on code that you wrote or have read. `--no-values` leaves the line out.
5. For each open goal ask whether it is true from the facts printed above it. If it is false, the code, the contract or an invariant is wrong. If it is true, give the tactic a lemma, or answer that goal in `proofs/Lib.antt`.
6. `cargo rattle status` lists each function and says whether a proof covers its contract, or `no-contract` (`cargo rattle contracts` prints the contracts). Run it last: a function that you meant to prove must have a contract. In a library it says `proved-alone` after `Proved`, because only a whole program (`src/main.rt`) gets a verdict.

Expect ten to twenty runs. Open goals are normal. Give every loop its invariant first, then look at what is left.

**Never get a yes by weakening the contract, by a stronger `requires` than the callers can meet, or by adding `unproved`, `axioms` or `proved = False`.** If a claim cannot be proved, say which goal is open and why. A contract can also be too weak and still prove: make sure it covers every case of the result, then break the code on purpose, in a copy of the file or with a change that you undo at once, check that `prove` refuses it, and put the code back as it was before you go on.

## A first example: a loop over a slice

`cargo rattle new tally --lib`, then these files. An AnTT file imports nothing by itself, so each of them starts with the same block. Missing imports are the commonest error, and unused ones do no harm. Drop a name that clashes with one of yours.

<!-- imports -->
```antt
from Prim.Native.Nat use suc, zero
from RattleGenerated.Prelude use
    Bool, Err, List, None, Ok, Option, Result, Some, [], bit_and, bit_or, bit_xor, cond, drop, eqb, false,
    inl, inr, leb, length, ltb, max, min, not, pos, refl, take, true, ℕ, ℤ, ⊤, ◌%◌, ◌&&◌, ◌*◌, ◌*ℤ◌, ◌++◌,
    ◌+◌, ◌+ℤ◌, ◌-◌, ◌-ℤ◌, ◌/◌, ◌<◌, ◌<ℤ◌, ◌>◌, ◌^◌, ◌||◌, ◌↔◌, ◌∷◌, ◌≡◌, ◌≢◌, ◌≤◌, ◌≤ℤ◌, ◌≥◌, ◌⊎◌
from Rattle.core.specs.Lemmas.Unsafe.Elements use
    at_back, at_bound, at_front, at_set, at_set_other, at_set_same, at_take, drop_next, has_some,
    swap_permutes, take_next
from native.List use
    elements, get_elem?, get_elem?-eq-get_or, get_elem?-eq-none, get_or, lengths, replicate, set
from std.List use Perm, append-nil, append_assoc
use std.List.Perm
from std.Path use ap, subst, sym, ◌∙◌
```

Below, `-- IMPORTS` stands for that block: paste it in its place, and leave no `-- IMPORTS` line behind. All `from` and `use` lines come first in a file, before the first definition. The first line of `src/lib.rt` says which systems the crate is for. Both are 64-bit, so `usize` is 64 bits; without the line every goal must also hold for 32 bits. With `x86_64-windows` in it, `check`, `run` and `build` work on Windows too; `prove` is about the program for Linux.

<!-- package: tally -->
<!-- file: src/lib.rt -->
```rattle
#![targets("x86_64-linux", "x86_64-windows")]

#[total]
pub fn sum(items: &[u32]) -> u64
    requires { length items.now < 2 ^ 32 }
    ensures { result ≡ specs.total items.now }
{
    let mut total: u64 = 0;
    for &x in items {
        total += x as u64;
    }
    total
}
```

The contract names `specs.total`, which `specs/Lib.antt` defines by cases on the list. Write `abbrev pub`, also for recursive definitions, so that the prover sees inside it. The type of a predicate (a statement about a list) ends in `Type 0`, as in `abbrev pub sorted : List ℕ → Type 0`.

<!-- file: specs/Lib.antt -->
```antt
-- IMPORTS

abbrev pub total : List ℕ → ℕ
total [] = 0
total (x ∷ rest) = x + total rest
```

A loop is named after its `for` variable, here `x`, so its invariant is `loop-x`. The invariant says what holds at the start of every turn, as a function of `now`. Here `now.total` is the running sum, `now.x-iterator` is the list of items not seen yet, and `now.items.now` is the whole slice. It also has to bound the sum, or the addition may overflow.

<!-- file: proofs/Invariants.antt -->
```antt
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.tally.crate.given use sum-given
from Rattle.tally.specs use total
-- IMPORTS

abbrev pub sum {𝓁} : sum-given {𝓁, _}
sum = record {
  loop-x = λ now.
    (now.total + total now.x-iterator ≡ total now.items.now) ×
    (length now.x-iterator ≤ length now.items.now) ×
    (now.total ≤ (length now.items.now - length now.x-iterator) * 4294967295);
}
```

The tactic does no induction. When a goal needs a fact about your spec for all lists, prove it as a lemma by cases and a recursive call, and add it to the rule set. The lemma has to be `pub` and above the `ruleset` line. This file replaces the one that `new` wrote. A file has one default tactic: either the line `pub from .. use with_iterators as default_tactic` or a `pub ruleset default_tactic = (..)`, never both.

<!-- file: proofs/Lib.antt -->
```antt
-- IMPORTS
from Rattle.alloc.specs.Lemmas.Collecting use with_iterators
from Rattle.tally.specs use total

pub total-append : (xs ys : List ℕ) → total (xs ++ ys) ≡ total xs + total ys
total-append [] ys = grind
total-append (x ∷ xs) ys = grind (total-append xs ys)

pub ruleset default_tactic = (with_iterators, total-append)
```

```console
$ cargo rattle prove
     Proving tally v0.1.0 (.)
      Proved `tally` (5 steps, 3.0s) for x86_64-linux
```

`sum` adds up as a fold, from the left. A `total` that is defined by cases, as above, adds from the right, and no tactic finds by itself that the two agree. So for `items.iter().sum()` with `ensures { result ≡ specs.total items.now }`, this is all of `proofs/Lib.antt` (with your crate's name in place of `tally`):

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

## A second example: an index loop and one open goal

A `while` loop in total code also needs a measure that falls each turn. After the invariant, one goal is left: after the loop, an index at or past the length holds nothing. It is true, and the tactic needs the lemma `get_elem?-eq-none` for it. An answer to a single goal goes in `proofs/Lib.antt`, in the shape that the output prints; `known` holds the facts printed above that goal.

<!-- package: peak -->
<!-- file: src/lib.rt -->
```rattle
#![targets("x86_64-linux", "x86_64-windows")]

ghost { from native.List use get_elem? as item_at };

#[total]
pub fn max_of(items: &[u32]) -> u32
    requires { 0 < length items.now }
    ensures upper { (i v : ℕ) → item_at items.now i ≡ Some v → v ≤ result }
    ensures member { (i : ℕ) × item_at items.now i ≡ Some result }
{
    let mut best = items[0];
    let mut i = 1;
    while i < items.len() {
        if items[i] > best {
            best = items[i];
        }
        i += 1;
    }
    best
}
```

A clause in `.rt` sees only the prelude's names and what a `ghost { from .. use .. };` line brings in. Name each clause (`upper`, `member`): the name shows in the goals. A loop that is not a `for` is named after the first variable of its condition, `i` here. A `&` parameter is `now.items.now` in an invariant and `now.items` in a measure.

<!-- file: proofs/Invariants.antt -->
```antt
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.peak.crate.given use max_of-given
-- IMPORTS

abbrev pub max_of {𝓁} : max_of-given {𝓁, _}
max_of = record {
  loop-i = λ now.
    (1 ≤ now.i) × (now.i ≤ length now.items.now) ×
    ((j v : ℕ) → j < now.i → get_elem? now.items.now j ≡ Some v → v ≤ now.best) ×
    ((k : ℕ) × (k < now.i) × (get_elem? now.items.now k ≡ Some now.best));
  loop-i-measure = λ now. length now.items - now.i;
}
```

<!-- file: proofs/Lib.antt -->
```antt
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Rattle.peak.crate.needs use max_of-returns-clause-upper-goal
-- IMPORTS

pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic

pub max_of-returns-clause-upper {𝓁} : max_of-returns-clause-upper-goal {𝓁}
max_of-returns-clause-upper known j v found = grind (get_elem?-eq-none, known.loop-i.invariant)
```

## How a contract sees values

| In Rust | In a contract, a spec or an invariant |
|---|---|
| `u8` to `u64`, `usize` | `ℕ`, where `-` stops at 0 |
| `i32` | `ℤ`: `x <ℤ pos 100`, `x +ℤ pos 1` |
| `bool` | `Bool`, which is not a proposition: write `b ≡ true` |
| `Vec<T>`, `[T; N]`, `&[T]` | `List T`. `xs[i]` is `get_elem? xs i ≡ Some v`. |
| `x: &T` | `x.now` |
| `x: &mut T` | `x.old` and `x.new` |
| `(A, B)` | a record with `.0` and `.1` |
| `Option<T>` | `Some v` and `None` |
| `f(a, b)`, `xs.len()` | `f a b`, `length xs.now`. Put spaces round every operator. |

Operators: `≡` equals, `≢` differs, `×` and (`(k : ℕ) × P` is "some k with P"), `⊎` or, `→` implies or for all, `↔` iff, `≤ < ≥ >`. Copy the symbols from this page. A function that a contract uses is named `specs.NAME`, and a function in a spec is applied without parentheses. Only the prelude's names are in scope in a contract (`length`, `take`, `drop`, `max`, `Some`, `None`): anything else, such as `get_elem?` or a fold, needs the `ghost` line of the example, or a definition in `specs/Lib.antt`. `result` is the return value, and a `&mut` parameter's final value is `v.new`. A `requires` that nothing can satisfy proves anything, so keep each one honest.

## The three mistakes that everybody makes

1. **Rust in a contract.** `==`, `&&`, `||`, `xs.len()`, `xs[i]`, `max(a, b)` and `i as u64` are Rust. Write `≡`, `×`, `⊎`, `length xs.now`, `get_elem? xs.now i ≡ Some v`, `max a b`.
2. **A missing import or ghost line.** A `.antt` file starts with the import block. A `.rt` contract that names `get_elem?` needs `ghost { from native.List use get_elem? };`. The compiler prints the line to add.
3. **A loop with no invariant, or one that forgets a fact.** A loop keeps only what its invariant says: add bounds such as `now.i ≤ length now.items.now`, lengths that stay the same, and what a later `+` needs to not overflow. Without a `#![targets(..)]` line that names only 64-bit systems, arithmetic on `usize` fails for 32 bits.

## Messages

| You see | It means | Do |
|---|---|---|
| `has goals that proofs/ doesn't answer` | no default tactic, or a loop has no invariant | `proofs/Lib.antt` needs `pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic`. If it has a default tactic, look for `given loop-x : ..`, two rows down |
| `has goals that its tactic doesn't prove`, with a `goal` line | a goal is left | see below |
| `given loop-x : ..` and `each loop's invariant is ⊤` | a loop has no invariant | `proofs/Invariants.antt`, in the shape printed |
| `is not in scope` | a name is missing | the message names the import to add |
| `values at this goal: ...` (or, from the tactic, `the hypotheses hold, and the goal fails`) | the goal does not follow from what is known there | fix the code, the contract or the invariant |
| `list a lemma about the terms that it did not look into` | the tactic lacks a fact | give a lemma as an argument, `grind (lemma)`, or prove it by cases and add it to the ruleset |
| `mark the function #[unconfined]` | a function prints | `#[unconfined]` above it, with no contract on it. That takes the function out of the proof: do it only for a function that prints, and tell the person that you did |
| `loop-i is not a field of record` | the invariant has the wrong name | a loop is named after its `for` variable or the first variable of its condition; `f = record { zzz = tt }` lists the names |

When a goal is left, read the facts printed above it. If it follows from them, add the lemma for the step. If the proof stops at the tactic's limit, cut the goal into typed steps: `let step : a ≡ b = grind_qf only (known.f.ensures.value) in grind only (step)`. `omega` decides linear facts about numbers. A fact is `known.STEP.FIELD`, exactly as printed: `known.requires`, `known.loop-i.invariant`, `known.push.ensures.value`.

## Habits from Rust that fail

- `+`, `-`, `*`, `[i]` and `as` are goals that the prover checks. A build with no proof (`cargo rattle build` and `run`) checks each index, sum, division and shift as the program runs, as Rust's debug build does, and a proved build has none of those checks; `--unchecked` leaves them out. A run that does not panic shows nothing about other inputs: only `prove` does. Bounds come from `requires` or from an invariant.
- Prefer `for` and `while` loops to iterator chains, closures that capture `&mut`, `dyn` and match guards, which are hard to prove anything about.
- A struct or enum value cannot go out of scope unless it is `Copy` or marked `#[derive(Drop)]`.
- Mark the code that you prove `#[total]`: without it nothing is promised about panics or termination.
- A name in a clause's pattern is a new variable: `Some limit ↦ ..` matches anything. Write `result ≡ Some types.LIMIT`.

## Pitfalls in proof files

- `yes` and `no` are constructors, so a pattern cannot use them as names. `as` and `open` are reserved words.
- There is no pattern `()`: give the argument a name and write `elim h [ ]`.
- To move lemmas into `proofs/Facts.antt`, start that file with the import block. In `proofs/Lib.antt` write `pub mod Facts` above every definition, then `from Rattle.NAME.crate.proofs.Facts use total-append`, with your crate for `NAME`. `use *` takes only a module below the file's own, so from `Invariants.antt` or another proof file, name what you want.
- For a record that another file uses, write `pub record Pair : Type 0 where` and under it `pub left : ℕ`: each field needs its own `pub`.
- The order is `abbrev pub`, not `pub abbrev`.

## More lemmas

`get_elem?` of a `set`, `take`, `drop` or `++` has lemmas in the import block: `at_set_same`, `at_set_other`, `at_front`, `at_back`, `at_take`, `take_next`, `drop_next`. Add them to the ruleset. For example `pub ruleset default_tactic = (with_iterators, at_set_same, at_set_other, elements, lengths)` proves a loop that swaps elements in place. `append-nil` and `append_assoc` are for `++`. The `.antt` files of both libraries are in the compiler package for Linux: Rattle's in `prove/source/library/`, AnTT's own in `lib/`. `grep -R` finds a lemma by a word of its name.
