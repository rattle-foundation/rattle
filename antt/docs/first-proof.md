# Your first proof in AnTT

This page is for AnTT alone: you write a definition and prove two facts about it, and check them with `antt`. It needs no Rattle compiler. To prove that a Rust-like function does what it promises, see [Your first proof in Rattle](../../rattle/docs/FIRST-PROOF.md).

This walks through one small project from nothing to a checked proof: a definition, two facts about it, and the three messages you will most likely meet on the way. Every snippet and every output below was produced by the real `antt` binary. The finished project is in [`first-proof/`](first-proof/), so you can check it yourself.

If you downloaded the AnTT package instead, you do not need to build anything: its folder `examples/first-proof/` holds this project, and `./antt check examples/first-proof` from the unpacked folder checks it. To follow the steps below with your own copy, make a folder `first/`, put the project file in it with `"std": "PATH/lib"` pointing at the package's `lib/` folder, and run `PATH/antt check src` there.

Otherwise you need a built `antt`: see [Building on macOS](building-on-macos.md), or run `cargo build --release -p antt` in `antt/` on Linux. The commands below run from `antt/docs/first-proof/` and call the binary as `antt`; put `antt/target/release` on your `PATH`, or write the path out.

## 1. Make a project

A project is a folder with a project file and a `src/` folder. The project file names the library and mounts the standard library:

```json
{"name": "first", "mounts": {"std": "../../lib"}}
```

`"std": "../../lib"` says where the folder holding `std` is, relative to the project file. If your project lives somewhere else, give the path to `antt/lib` in your Rattle checkout.

## 2. Write a definition and two proofs

Put this in `src/Lib.antt`:

```
from std.Path use ap, refl, ◌≡◌

-- The natural numbers: zero, and one more than a natural number.
data Nat : Type 0 where
  zero : Nat
  suc : Nat → Nat

-- Addition, by recursion on the first argument.
plus : Nat → Nat → Nat
plus zero m = m
plus (suc n) m = suc (plus n m)

-- 0 + n = n holds by the definition alone.
zero_plus : (n : Nat) → plus zero n ≡ n
unfolding plus
zero_plus n = refl

-- n + 0 = n needs induction on n.
plus_zero : (n : Nat) → plus n zero ≡ n
unfolding plus
plus_zero zero = refl
plus_zero (suc n) = ap suc (plus_zero n)
```

Some things to notice:

- `from std.Path use …` brings in equality (`◌≡◌`, written `a ≡ b`), `refl` (a thing equals itself) and `ap` (equal inputs give equal outputs).
- `unfolding plus` lets the checker compute with `plus`'s clauses while it checks the proof. Without it, `plus` stays opaque and `refl` would not see that `plus zero n` is `n`.
- `plus_zero` is a proof by induction written as an ordinary recursive function: the `zero` case is `refl`, and the `suc n` case uses the proof for `n`.

## 3. Check it

```
$ antt check src
src/Lib.antt: 4 declaration(s) admitted, 0 rejected, 0 with holes
antt-project.json: library `first`: 1 module(s), 4 declaration(s) admitted, 0 not, with 1 module(s) of its dependencies (1 elaborated)
antt-project.json: 1 library checked together: 1 module(s), 4 declaration(s) admitted, 0 not, in 0.02 s
```

Exit status 0, all four declarations admitted. That is a first run; run it again and the lines also say what was taken from the cache instead of checked again.

## 4. Read the errors

The checker is meant to be read. These are three mistakes worth making once on purpose.

### A universe needs a level

Write `data Nat : Type where`, leaving off the `0`:

```
src/Lib.antt:4:17: Parse: expected a universe level: a numeral, a level name, `_`, or `(ℓ ⊔ ℓ')`, `(ℓ + 1)`, found `where`
```

`Type` always takes a level: `Type 0` is the universe of ordinary data.

### Leave a hole and ask for the goal

Not sure what the `suc n` case needs? Write `?` there:

```
plus_zero (suc n) = ?
```

and check with `--allow-holes`:

```
$ antt check --allow-holes src/Lib.antt
src/Lib.antt:22:21: goal ? in `plus_zero`
    n : Nat
    unfolding plus
  ⊢ plus (suc n) 0 ≡ suc n  (computed: suc (plus n 0) ≡ suc n)
```

Above the line is what you have: `n`, and the definitions you may unfold. Below it is what you owe. The `computed:` part is the goal after `plus` has run one step: `suc (plus n 0) ≡ suc n`. That is `suc` applied to both sides of `plus n 0 ≡ n`, which is exactly what `plus_zero n` proves, so the answer is `ap suc (plus_zero n)`.

### A proof of the wrong thing

Forget the `ap suc` and write `plus_zero (suc n) = plus_zero n`:

```
src/Lib.antt:22:21: TypeMismatch: in `plus_zero`: expected type `plus (suc n) 0 ≡ suc n`, but this has type `plus n 0 ≡ n`
  computed as far as they go, the two types are `Path Nat (suc (plus n 0)) (suc n)` (expected) and `Path Nat (plus n 0) n` (found)
  `plus n 0` computes no further: `plus` matches on `n`
src/Lib.antt:1:19: warning: `ap` is brought in here and nothing in this file uses it: take it off the `use` line
```

The message gives both types, both computed as far as they go, and says why `plus n 0` stops: `plus` matches on its first argument and `n` is a variable. That is why this proof needs induction while `zero_plus` did not. The warning is a second hint: you imported `ap` and never used it.

Put `ap suc (plus_zero n)` back and the check passes again.

## Where next

- [Your second proof](second-proof.md) puts two lists together and counts the items, by the same kind of induction.
- [Reading an AnTT error](reading-errors.md) shows ten small mistakes and how to fix each one.
- [The primer](primer.md) covers the language properly: data, records, paths, cubes and tactics.
- [Pitfalls](primer-pitfalls.md) lists the mistakes people make most.
- [Goals](primer-goals.md) says more about reading goal displays.
