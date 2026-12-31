# Loops and lists, proved from start to end

[Your first proof](FIRST-PROOF.md) shows one loop and its invariant. This page takes functions that a Rust programmer writes early, and for each one shows the code, what `cargo rattle prove` says about it, and the files that make the proof go through.

An invariant is something that is true each time the loop comes round. The checker does not guess it: after a loop it knows of the changed variables only what the invariant says. The files below were written for these functions, and each output is from a run of them on Linux. A line that is only `...` means that lines were left out here.

## Is the list in order?

The contract says that when the answer is `true`, each element is at most the next one.

```console
$ cargo rattle new --lib sorted_check
$ cd sorted_check
```

`src/lib.rt`:

```rust
ghost { from native.List use get_elem? as item_at };

/// Whether every element is at most the one after it.
pub fn is_sorted(xs: &[u32]) -> bool
    ensures { result ≡ true → (i a b : ℕ) → item_at xs.now i ≡ Some a → item_at xs.now (i + 1) ≡ Some b → a ≤ b }
{
    for w in xs.windows(2) {
        if w[0] > w[1] {
            return false;
        }
    }
    true
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 3 goals not proved (each is above, with the facts that it may use):
  src/lib.rt:8  is_sorted-in_bounds-w : 0 < (length in-Some.field-0.now)
      fails at now.w-iterator.rest = [], now.w-iterator.size = 0, in-Some.field-0.now = [], next.result = Some({ now: [] }), borrow-next.new.rest = [], windows.re...
  src/lib.rt:8  is_sorted-in_bounds-w-2 : 1 < (length in-Some.field-0.now)
  src/lib.rt:12  is_sorted-returns : ⟦result ≡ true → (i a b : ℕ) → item_at xs.now i ≡ Some a → item_at xs.now (i + 1) ≡ Some b → a ≤ b⟧ where xs = args.xs, result = true
help: `is_sorted` has a loop with no invariant (`w`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo-rattle prove --fill`, which guesses some and writes them only if all is then proved
help: how long a piece of `windows(2)` is must be in the invariant. A proposal, to check with `prove`, for the record in proofs/Invariants.antt: loop-w = λ now. now.w-iterator.size ≡ 2;
help: the library's rule set `windows` knows the laws of what is left of a list, `drop k xs`. To try it, the line in proofs/Lib.antt is: pub from Rattle.core.specs.Lemmas.Loops use windows as default_tactic
error: the proof of `sorted_check` failed, so nothing is proved
```

`w` is one window of two elements, and `loop-w` is the loop's own state. The invariant says four things: a window has two elements, what is left is no longer than the list, what is left is the end of the list, and every pair before it is in order. The rule set `windows` supplies the laws of `drop`.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.sorted_check.crate.given use is_sorted-given
from RattleGenerated.Prelude use Some, drop, length, ℕ, ◌+◌, ◌-◌, ◌<◌, ◌≡◌, ◌≤◌
from native.List use get_elem?

abbrev pub is_sorted {𝓁} : is_sorted-given {𝓁, _}
is_sorted = record {
  loop-w = λ now. (now.w-iterator.size ≡ 2)
    × (length now.w-iterator.rest ≤ length now.xs.now)
    × (now.w-iterator.rest ≡ drop (length now.xs.now - length now.w-iterator.rest) now.xs.now)
    × ((i a b : ℕ) → i + length now.w-iterator.rest < length now.xs.now
        → get_elem? now.xs.now i ≡ Some a → get_elem? now.xs.now (i + 1) ≡ Some b → a ≤ b);
}
```

`proofs/Lib.antt`:

```text
pub from Rattle.core.specs.Lemmas.Loops use windows as default_tactic
```

Run `cargo rattle prove` again:

```text
...
      Proved `sorted_check` (5 steps, 4.5s) for x86_64-linux
...
```

## Does it start with this?

Both answers have a contract: `ensures yes` and `ensures no`.

```console
$ cargo rattle new --lib prefix_check
$ cd prefix_check
```

`src/lib.rt`:

```rust
pub fn starts_with(s: &[u8], prefix: &[u8]) -> bool
    ensures yes { result ≡ true → take (length prefix.now) s.now ≡ prefix.now }
    ensures no { result ≡ false → take (length prefix.now) s.now ≢ prefix.now }
{
    if prefix.len() > s.len() {
        return false;
    }
    let mut i = 0;
    while i < prefix.len() {
        if s[i] != prefix[i] {
            return false;
        }
        i += 1;
    }
    true
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 2 goals not proved (each is above, with the facts that it may use):
  src/lib.rt:11  starts_with-returns-then-s-prefix-clause-no : ⟦result ≡ false → take (length prefix.now) s.now ≢ prefix.now⟧ where s = args.s, prefix = args.prefix, result = false
  src/lib.rt:15  starts_with-returns-clause-yes : ⟦result ≡ true → take (length prefix.now) s.now ≡ prefix.now⟧ where s = args.s, prefix = args.prefix, result = true
help: `starts_with` has a loop with no invariant (`i`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo-rattle prove --fill`, which guesses some and writes them only if all is then proved
help: `loop-i` compares two lists from the start. A proposal, to check with `prove`, for the record in proofs/Invariants.antt: loop-i = λ now. take now.i now.s.now ≡ take now.i now.prefix.now; with `prefixes` of Rattle.core.specs.Lemmas.Loops as the default tactic
help: to answer `starts_with-returns-then-s-prefix-clause-no` by hand, if it is true, paste this at the end of proofs/Lib.antt. `grind_qf` is a first try and may fail:
  -- these two lines go at the top of the file, once:
  from RattleGenerated.Prelude use ThisTarget
  mod proofs ⦃this_target : ThisTarget⦄ where

  from Rattle.prefix_check.crate.needs use starts_with-returns-then-s-prefix-clause-no-goal
  -- known.this-call : ThisCall
  -- known.args : { s : slice-RefSlice-Value ℕ; prefix : slice-RefSlice-Value ℕ; }
  -- known.target : Target
  -- known.target-width : address_space target ≡ 2 ^ usize_bits
  -- known.ranges : { s-length : (2 * (length args.s.now)) < (address_space target); s-items : EachItem ℕ (λ item. item < (2 ^ 8)) args.s.now; prefix-le...
  -- known.len : { result : ℕ; ensures : { value : ⟦result ≡ length self.now⟧ where self = args.prefix, result = len.result; }; range : len.result < (ad...
  -- known.len-2 : { result : ℕ; ensures : { value : ⟦result ≡ length self.now⟧ where self = args.s, result = len-2.result; }; range : len-2.result < (a...
  -- known.if-len-len : { is : len.result ≤ len-2.result; }
  -- known.loop-i : { i : ℕ; invariant : ⊤; }
  -- known.ranges-loop-i : { i : loop-i.i < (address_space target); }
  -- known.len-3 : { result : ℕ; ensures : { value : ⟦result ≡ length self.now⟧ where self = args.prefix, result = len-3.result; }; range : len-3.result...
  -- known.loop-i-test : { is : loop-i.i < len-3.result; }
  -- and 5 more lines, above
  -- to show: ⟦result ≡ false → take (length prefix.now) s.now ≢ prefix.now⟧ where s = args.s, prefix = args.prefix, result = false
  pub starts_with-returns-then-s-prefix-clause-no {𝓁} : starts_with-returns-then-s-prefix-clause-no-goal {𝓁}
  starts_with-returns-then-s-prefix-clause-no known = grind_qf
error: the proof of `prefix_check` failed, so nothing is proved
```

The loop compares the two slices from the start, so what it knows after `i` turns is that their first `i` elements are equal. That is the whole invariant.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.prefix_check.crate.given use starts_with-given
from RattleGenerated.Prelude use take, ◌≡◌

abbrev pub starts_with {𝓁} : starts_with-given {𝓁, _}
starts_with = record {
  loop-i = λ now. take now.i now.s.now ≡ take now.i now.prefix.now;
}
```

`proofs/Lib.antt`:

```text
pub from Rattle.core.specs.Lemmas.Loops use prefixes as default_tactic
```

Run `cargo rattle prove` again:

```text
...
      Proved `prefix_check` (5 steps, 4.7s) for x86_64-linux
...
```

## How often is each byte there?

There is no contract here. There is still something to prove: `n + 1` must fit in a `usize`.

```console
$ cargo rattle new --lib frequency
$ cd frequency
```

`src/lib.rt`:

```rust
use std::collections::HashMap;

/// How often each byte stands in `s`.
pub fn frequency(s: &[u8]) -> HashMap<u8, usize> {
    let mut out: HashMap<u8, usize> = HashMap::new();
    for &c in s {
        let n = match out.get(&c) {
            Some(&n) => n,
            None => 0,
        };
        out.insert(c, n + 1);
    }
    out
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 1 goal not proved (each is above, with the facts that it may use):
  src/lib.rt:11  frequency-overflow_add-n : (match-get.n + 1) < (address_space target)
help: `frequency` has a loop with no invariant (`c`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo-rattle prove --fill`, which guesses some and writes them only if all is then proved
help: `loop-c` stores into `out`. Its invariant has to say what `out` holds after the elements walked so far, such as a bound on every value in it
help: to answer `frequency-overflow_add-n` by hand, if it is true, paste this at the end of proofs/Lib.antt. `grind_qf` is a first try and may fail:
  -- these two lines go at the top of the file, once:
  from RattleGenerated.Prelude use ThisTarget
  mod proofs ⦃this_target : ThisTarget⦄ where

  from Rattle.frequency.crate.needs use frequency-overflow_add-n-goal
  -- known.this-call : ThisCall
  -- known.args : { s : slice-RefSlice-Value ℕ; }
  -- known.target : Target
  -- known.target-width : address_space target ≡ 2 ^ usize_bits
  -- known.ranges : { s-length : (2 * (length args.s.now)) < (address_space target); s-items : EachItem ℕ (λ item. item < (2 ^ 8)) args.s.now; }
  -- known.new-out : { result : collections-hash_map-map-HashMap-Value ℕ ℕ hash-build-FoldState-Value; ensures : { value : ⟦specs.hashed.IsEmptyMap resu...
  -- known.into_iter : { result : slice-iter-Iter-Value ℕ; ensures : { value : ⟦into_iter_gives self result⟧ where self = args.s, result = into_iter.res...
  -- known.loop-c : { out : collections-hash_map-map-HashMap-Value ℕ ℕ hash-build-FoldState-Value; c-iterator : slice-iter-Iter-Value ℕ; invariant : ⊤; }
  -- known.borrow-next : { new : slice-iter-Iter-Value ℕ; }
  -- known.next : { result : option-Option-Value (RefValue ℕ); ensures : { value : ⟦next_gives self.old result self.new⟧ where self = { old = loop-c.c-i...
  -- known.in-Some : { field-0 : RefValue ℕ; is : next.result ≡ option-Option-make-Some (RefValue ℕ) in-Some.field-0; }
  -- known.ranges-value-field-0 : { c : in-Some.field-0.now < (2 ^ 8); }
  -- and 8 more lines, above
  -- to show: (match-get.n + 1) < (address_space target)
  pub frequency-overflow_add-n {𝓁} : frequency-overflow_add-n-goal {𝓁}
  frequency-overflow_add-n known = grind_qf
error: the proof of `frequency` failed, so nothing is proved
```

`n + 1` fits because a count is at most the number of bytes walked so far, and those and the bytes left are no more than the length of `s`. The invariant says that. Here the default tactic does not get there alone, so two goals are answered by hand, with the library's lemma `count_step`.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.frequency.crate.given use frequency-given
from RattleGenerated.Prelude use Some, eqb, length, ℕ, ◌+◌, ◌≡◌, ◌≤◌
from Rattle.std.specs.Collections.Hashed use lookup

abbrev pub frequency {𝓁} : frequency-given {𝓁, _}
frequency = record {
  loop-c = λ now. (length now.c-iterator ≤ length now.s.now)
    × ((k v : ℕ) → lookup now.out (eqb k) ≡ Some v → v + length now.c-iterator ≤ length now.s.now);
}
```

`proofs/Lib.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from RattleGenerated.Prelude use length
from Rattle.core.specs.Lemmas.Auto use auto
from Rattle.core.specs.Lemmas.Traits.Hash use default_hasher
from Rattle.std.specs.Lemmas.Lookups use count_step, with_maps
from Rattle.frequency.crate.needs use frequency-loop-c-preserved-goal, frequency-overflow_add-n-goal

pub ruleset default_tactic = (auto, with_maps)

-- `n + 1` fits: the count of this byte and the bytes that are left are no more than the length of `s`.
pub frequency-overflow_add-n {𝓁} : frequency-overflow_add-n-goal {𝓁}
frequency-overflow_add-n known = grind (known.loop-c.invariant.1 known.in-Some.field-0.now)

-- One more turn keeps both halves of the invariant. `count_step` is the library's step for a count in a map.
pub frequency-loop-c-preserved {𝓁} : frequency-loop-c-preserved-goal {𝓁}
frequency-loop-c-preserved known = (grind (known.loop-c.invariant.0),
    count_step _ known.loop-c.out known.borrow-insert.new known.in-Some.field-0.now known.match-get.n
      (length known.borrow-next.new) (length known.args.s.now) (λ a b. grind)
      (known.insert.ensures.value default_hasher).1.lookups (grind (known.loop-c.invariant.1))
      (grind (known.loop-c.invariant.1 known.in-Some.field-0.now)))
```

Run `cargo rattle prove` again:

```text
...
      Proved `frequency` (5 steps, 7.8s) for x86_64-linux
...
```

## Bubble sort

The contract says that the result is in order and holds the same elements as before. `Sorted` is a word of this program, so it stands in `specs/`.

```console
$ cargo rattle new --lib bubble
$ cd bubble
```

`src/lib.rt`:

```rust
ghost { from std.List use Perm };

pub fn bubble(v: &mut Vec<u32>)
    ensures sorted { specs.Sorted v.new }
    ensures same { Perm v.old v.new }
{
    let n = v.len();
    for _round in 0..n {
        for i in 1..n {
            if v[i - 1] > v[i] {
                v.swap(i - 1, i);
            }
        }
    }
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 4 goals not proved (each is above, with the facts that it may use):
  src/lib.rt:10  bubble-in_bounds-value : (loop-i.i - 1) < (length deref.result.now)
      fails at now.i = 1, now._round = 0, deref.result.now = [], len-n.result = 2, usize::BITS = 32
  src/lib.rt:10  bubble-in_bounds-value-2 : loop-i.i < (length deref-2.result.now)
  src/lib.rt:14  bubble-returns-clause-sorted : ⟦specs.Sorted v.new⟧ where v = args.v
  src/lib.rt:14  bubble-returns-clause-same : ⟦Perm v.old v.new⟧ where v = args.v
help: `bubble` has a loop with no invariant (`_round`, `i`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo-rattle prove --fill`, which guesses some and writes them only if all is then proved
help: `loop-_round` and `loop-i` move the elements of `v` about. The invariant has to say which part is in order already, and that nothing was lost: `Perm now.v-initial.old now.v.old`
error: the proof of `bubble` failed, so nothing is proved
```

This one is real work, and it is the author's: an invariant for each of the two loops, in words of its own (`Settled`, `Largest`, `Passed`), and lemmas about those words. From the library it takes only the laws of `Perm` and of `swap`.

`specs/Lib.antt`:

```text
from Prim.Native.Nat use suc, ◌-◌
from RattleGenerated.Prelude use List, ℕ, ◌+◌, ◌<◌, ◌≤◌, ◌≡◌
from native.List use get_elem?, length
from std.List use Perm
from RattleGenerated.Prelude use Some

-- No element is larger than one that stands after it, among those from `n - r` on.
abbrev pub Settled : List ℕ → (n r : ℕ) → Type 0
Settled xs n r = (i j a b : ℕ) → i < j → n ≤ j + r → get_elem? xs i ≡ Some a → get_elem? xs j ≡ Some b → a ≤ b

-- The element at `top` is the largest up to there.
abbrev pub Largest : List ℕ → (top : ℕ) → Type 0
Largest xs top = (k a b : ℕ) → k ≤ top → get_elem? xs k ≡ Some a → get_elem? xs top ≡ Some b → a ≤ b

-- Once a round has passed the place `n - r - 1`, the largest of what is not settled stands there.
abbrev pub Passed : List ℕ → (n r i : ℕ) → Type 0
Passed xs n r i = (j : ℕ) → j + r + 1 ≡ n → j < i → Largest xs j

-- what holds between two rounds
pub record Round (old new : List ℕ) (n r : ℕ) : Type 0 where
  pub len : n ≡ length new
  pub perm : Perm old new
  pub settled : Settled new n r

-- what holds at each neighbour that a round looks at
pub record Step (old new : List ℕ) (n r i : ℕ) : Type 0 where
  pub round : Round old new n r
  pub one : 1 ≤ i
  pub unsettled : r < n
  pub largest : Largest new (i - 1)
  pub passed : Passed new n r i

abbrev pub Sorted : List ℕ → Type 0
Sorted xs = (i j a b : ℕ) → i < j → get_elem? xs i ≡ Some a → get_elem? xs j ≡ Some b → a ≤ b
```

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.bubble.crate.given use bubble-given
from Rattle.bubble.specs use Round, Step

abbrev pub bubble {𝓁} : bubble-given {𝓁, _}
bubble = record {
  loop-_round = λ now. Round now.v-initial.old now.v.old now.n now._round;
  loop-i = λ now. Step now.v-initial.old now.v.old now.n now._round now.i;
}
```

`proofs/Lib.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Prim.Native.Nat use suc, zero, ℕ, ◌+◌, ◌-◌, ◌<◌, ◌≤◌
from Rattle.core.specs.Lemmas.Auto use auto
from Rattle.core.specs.Lemmas.Unsafe.Elements use at_bound, at_set, swap_permutes
from Rattle.bubble.specs use Largest, Passed, Round, Settled, Sorted, Step
from native.List use get_elem?, length, length-set, set
from std.List use List, Perm
from std.Logic use inl, inr, ◌≢◌, ◌⊎◌
from std.Option use some
from std.Path use ap, refl, subst, sym, ◌≡◌
use std.List.Perm
from Rattle.bubble.crate.needs use bubble-loop-_round-init-goal, bubble-loop-_round-preserved-goal, bubble-loop-i-init-goal, bubble-loop-i-preserved-goal

pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic

le_or_lt : (m n : ℕ) → (m ≤ n) ⊎ (n < m)
le_or_lt zero _ = inl (omega)
le_or_lt (suc _) zero = inr (omega)
le_or_lt (suc m) (suc n) = elim (le_or_lt m n) [ inl low ↦ inl (omega only low) | inr high ↦ inr (omega only high) ]

-- what a swap of two neighbours leaves at each place
pub swapped : (xs : List ℕ) (i x y k : ℕ) {z : ℕ} → get_elem? (set (set xs i y) (suc i) x) k ≡ some z
    → ((k ≡ suc i) × (z ≡ x)) ⊎ (((k ≡ i) × (z ≡ y)) ⊎ ((k ≢ suc i) × ((k ≢ i) × (get_elem? xs k ≡ some z))))
swapped xs i x y k found = elim (at_set (set xs i y) (suc i) k x found)
    [ inl here ↦ inl here
    | inr other ↦ elim (at_set xs i k y other.1)
        [ inl low ↦ inr (inl low)
        | inr rest ↦ inr (inr (other.0, rest)) ] ]

-- an element of the new list stood at a place before `j` of the old one
from_before : (xs : List ℕ) (i x y j b k a : ℕ) → suc i < j → get_elem? xs i ≡ some x → get_elem? xs (suc i) ≡ some y
    → ((k a : ℕ) → k < j → get_elem? xs k ≡ some a → a ≤ b)
    → k < j → get_elem? (set (set xs i y) (suc i) x) k ≡ some a → a ≤ b
from_before xs i x y j b k a far at_i at_next below before found = elim (swapped xs i x y k found)
    [ inl high ↦ grind only (high.1, below i x (omega only far) at_i)
    | inr rest ↦ elim rest
        [ inl low ↦ grind only (low.1, below (suc i) y far at_next)
        | inr same ↦ below k a before same.1.1 ] ]

-- a swap happens only where nothing is settled yet
room : (xs : List ℕ) (n r i x y : ℕ) → Settled xs n r → get_elem? xs i ≡ some x → get_elem? xs (suc i) ≡ some y
    → y < x → suc i + r < n
room xs n r i x y settled at_i at_next less = elim (le_or_lt n (suc i + r))
    [ inl far ↦ absurd (omega only (less, settled i (suc i) x y (omega) far at_i at_next))
    | inr near ↦ near ]

kept_beyond : (xs : List ℕ) (i x y k : ℕ) {z : ℕ} → suc i < k → get_elem? (set (set xs i y) (suc i) x) k ≡ some z
    → get_elem? xs k ≡ some z
kept_beyond xs i x y k far found = elim (swapped xs i x y k found)
    [ inl high ↦ absurd (omega only (far, high.0))
    | inr rest ↦ elim rest [ inl low ↦ absurd (omega only (far, low.0)) | inr same ↦ same.1.1 ] ]

pub settled_swap : (xs : List ℕ) (n r i x y : ℕ) → Settled xs n r → get_elem? xs i ≡ some x
    → get_elem? xs (suc i) ≡ some y → y < x → Settled (set (set xs i y) (suc i) x) n r
settled_swap xs n r i x y settled at_i at_next less k j a b before far found_a found_b =
    from_before xs i x y j b k a (omega only (room xs n r i x y settled at_i at_next less, far)) at_i at_next
      (λ k' a' lt at'. settled k' j a' b lt far at'
        (kept_beyond xs i x y j (omega only (room xs n r i x y settled at_i at_next less, far)) found_b))
      before found_a

-- after the swap the larger one stands at `i + 1`
pub largest_swap : (xs : List ℕ) (i x y : ℕ) → Largest xs i → get_elem? xs i ≡ some x
    → get_elem? xs (suc i) ≡ some y → y < x → Largest (set (set xs i y) (suc i) x) (suc i)
largest_swap xs i x y largest at_i at_next less k a b within found_a found_b = elim (swapped xs i x y (suc i) found_b)
    [ inl top ↦ elim (swapped xs i x y k found_a)
        [ inl high ↦ omega only (high.1, top.1)
        | inr rest ↦ elim rest
            [ inl low ↦ omega only (low.1, top.1, less)
            | inr same ↦ grind only (top.1, largest k a x (omega only (within, same.0, same.1.0)) same.1.1 at_i) ] ]
    | inr rest ↦ elim rest
        [ inl low ↦ absurd (omega only (low.0))
        | inr same ↦ absurd (same.0 refl) ] ]

-- with no swap the larger one is already there
pub largest_keep : (xs : List ℕ) (i x y : ℕ) → Largest xs i → get_elem? xs i ≡ some x
    → get_elem? xs (suc i) ≡ some y → x ≤ y → Largest xs (suc i)
largest_keep xs i x y largest at_i at_next more k a b within found_a found_b = elim (le_or_lt k i)
    [ inl old ↦ grind only (largest k a x old found_a at_i, at_next, found_b, more)
    | inr last ↦ grind only (last, within, found_a, found_b) ]

pub passed_swap : (xs : List ℕ) (n r i x y : ℕ) → Settled xs n r → Largest xs i → get_elem? xs i ≡ some x
    → get_elem? xs (suc i) ≡ some y → y < x → Passed (set (set xs i y) (suc i) x) n r (suc (suc i))
passed_swap xs n r i x y settled largest at_i at_next less j here within = elim (le_or_lt (suc i) j)
    [ inl last ↦ subst (Largest (set (set xs i y) (suc i) x)) (omega only (last, within))
        (largest_swap xs i x y largest at_i at_next less)
    | inr early ↦ absurd (omega only (early, here, room xs n r i x y settled at_i at_next less)) ]

pub passed_keep : (xs : List ℕ) (n r i x y : ℕ) → Passed xs n r (suc i) → Largest xs i → get_elem? xs i ≡ some x
    → get_elem? xs (suc i) ≡ some y → x ≤ y → Passed xs n r (suc (suc i))
passed_keep xs n r i x y passed largest at_i at_next more j here within = elim (le_or_lt (suc i) j)
    [ inl last ↦ subst (Largest xs) (omega only (last, within)) (largest_keep xs i x y largest at_i at_next more)
    | inr early ↦ passed j here early ]

-- at the end of a round one more place is settled
pub settled_round : (xs : List ℕ) (n r i : ℕ) → Settled xs n r → Passed xs n r i → n ≤ i → Settled xs n (suc r)
settled_round xs n r i settled passed over k j a b before far found_a found_b = elim (le_or_lt n (j + r))
    [ inl old ↦ settled k j a b before old found_a found_b
    | inr new ↦ passed j (omega only (new, far)) (omega only (new, over)) k a b (omega only before) found_a found_b ]

pub first_largest : (xs : List ℕ) → Largest xs 0
first_largest xs k a b within found_a found_b = grind only (within, found_a, found_b)

pub none_settled : (xs : List ℕ) → Settled xs (length xs) 0
none_settled xs i j a b _ far _ found_b = absurd (omega only (far, at_bound xs j found_b))

pub round_first : (xs : List ℕ) (n : ℕ) → n ≡ length xs → Round xs xs n 0
round_first xs n is_length = record {
  len = is_length;
  perm = Perm.refl xs;
  settled = subst (λ m. Settled xs m 0) (sym is_length) (none_settled xs);
}

pub step_first : (start xs : List ℕ) (n r i : ℕ) → Round start xs n r → r < n → i ≡ 1 → Step xs xs n r i
step_first start xs n r i round below is_one = record {
  round = record { len = round.len; perm = Perm.refl xs; settled = round.settled; };
  one = omega only is_one;
  unsettled = below;
  largest = subst (Largest xs) (omega only is_one) (first_largest xs);
  passed = λ j here before. subst (Largest xs) (omega only (is_one, before)) (first_largest xs);
}

pub step_swap : (start old new : List ℕ) (n r i next p x y : ℕ) → Step start old n r i → i ≡ suc p → next ≡ suc i
    → i < n → get_elem? old p ≡ some x → get_elem? old (suc p) ≡ some y → y < x → new ≡ set (set old p y) (suc p) x
    → Step start new n r next
step_swap start old new n r i next p x y step is_next goes_on in_range at_p at_next less swap =
  let at_i : Largest old p = subst (Largest old) (omega only is_next) step.largest in
  record {
    round = record {
      len = grind (step.round.len, ap length swap, length-set (set old p y) (suc p) x, length-set old p y);
      perm = Perm.trans step.round.perm
        (subst (Perm old) (sym swap) (Perm.symm (swap_permutes old p (suc p) at_p at_next)));
      settled = subst (λ list. Settled list n r) (sym swap)
        (settled_swap old n r p x y step.round.settled at_p at_next less);
    };
    one = omega only (goes_on, step.one);
    unsettled = step.unsettled;
    largest = subst (λ list. Largest list (next - 1)) (sym swap)
      (subst (Largest (set (set old p y) (suc p) x)) (omega only (is_next, goes_on))
        (largest_swap old p x y at_i at_p at_next less));
    passed = subst (λ list. Passed list n r next) (sym swap)
      (subst (Passed (set (set old p y) (suc p) x) n r) (omega only (is_next, goes_on))
        (passed_swap old n r p x y step.round.settled at_i at_p at_next less));
  }

pub step_keep : (start old new : List ℕ) (n r i next p x y : ℕ) → Step start old n r i → i ≡ suc p → next ≡ suc i
    → get_elem? old p ≡ some x → get_elem? old (suc p) ≡ some y → x ≤ y → new ≡ old → Step start new n r next
step_keep start old new n r i next p x y step is_next goes_on at_p at_next more same =
  let at_i : Largest old p = subst (Largest old) (omega only is_next) step.largest in
  let before : Passed old n r (suc p) = subst (Passed old n r) is_next step.passed in
  subst (λ list. Step start list n r next) (sym same) record {
    round = step.round;
    one = omega only (goes_on, step.one);
    unsettled = step.unsettled;
    largest = subst (Largest old) (omega only (is_next, goes_on)) (largest_keep old p x y at_i at_p at_next more);
    passed = subst (Passed old n r) (omega only (is_next, goes_on))
      (passed_keep old n r p x y before at_i at_p at_next more);
  }

pub round_next : (start mid xs : List ℕ) (n r i next : ℕ) → Round start mid n r → Step mid xs n r i → n ≤ i
    → next ≡ suc r → Round start xs n next
round_next start mid xs n r i next round step over goes_on = record {
  len = step.round.len;
  perm = Perm.trans round.perm step.round.perm;
  settled = subst (Settled xs n) (sym goes_on) (settled_round xs n r i step.round.settled step.passed over);
}

pub bubble-loop-_round-init {𝓁} : bubble-loop-_round-init-goal {𝓁}
bubble-loop-_round-init known = round_first _ _ (grind)

pub bubble-loop-i-init {𝓁} : bubble-loop-i-init-goal {𝓁}
bubble-loop-i-init known = step_first _ _ _ _ _ known.loop-_round.invariant (grind) (grind)

pub bubble-loop-i-preserved {𝓁} : bubble-loop-i-preserved-goal {𝓁}
bubble-loop-i-preserved known = elim known.if-deref-deref.branch
  [ inl way ↦ step_swap _ _ _ _ _ _ _ (known.loop-i.i - 1) known.element-value.value known.element-value-2.value
      known.loop-i.invariant (grind (known.loop-i.invariant.one)) (grind) (grind) (grind) (grind) way.if-deref-deref.is (grind)
  | inr way ↦ step_keep _ _ _ _ _ _ _ (known.loop-i.i - 1) known.element-value.value known.element-value-2.value
      known.loop-i.invariant (grind (known.loop-i.invariant.one)) (grind) (grind) (grind) way.if-deref-deref.is (grind) ]

pub bubble-loop-_round-preserved {𝓁} : bubble-loop-_round-preserved-goal {𝓁}
bubble-loop-_round-preserved known =
  round_next _ _ _ _ _ _ _ known.loop-_round.invariant known.loop-i.invariant (grind) (grind)
```

Run `cargo rattle prove` again:

```text
...
      Proved `bubble` (5 steps, 9.7s) for x86_64-linux
...
```

## Does a list hold anything twice?

The contract says that when the answer is `false`, no two places of the list hold the same value.

```console
$ cargo rattle new --lib has_duplicate
$ cd has_duplicate
```

`src/lib.rt`:

```rust
use std::collections::HashSet;

ghost { from native.List use get_elem? as item_at };

pub fn has_duplicate(xs: &[u32]) -> bool
    ensures no { result ≡ false → (i j v : ℕ) → i < j → item_at xs.now i ≡ Some v → item_at xs.now j ≢ Some v }
{
    let mut seen = HashSet::new();
    for &x in xs {
        if !seen.insert(x) {
            return true;
        }
    }
    false
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 1 goal not proved (each is above, with the facts that it may use):
  src/lib.rt:14  has_duplicate-returns-clause-no : ⟦result ≡ false → (i j v : ℕ) → i < j → item_at xs.now i ≡ Some v → item_at xs.now j ≢ Some v⟧ where xs = args.xs, result = false
help: `has_duplicate` has a loop with no invariant (`x`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo rattle prove --fill`, which guesses some and writes them only if all is then proved
help: `loop-x` puts each element into a set and stops at one that is there already. A proposal, to check with `prove`, for the record in proofs/Invariants.antt: loop-x = λ now. (length now.x-iterator ≤ length now.xs.now) × (now.x-iterator ≡ drop (length now.xs.now - length now.x-iterator) now.xs.now) × ((i v : ℕ) → i + length now.x-iterator < length now.xs.now → get_elem? now.xs.now i ≡ Some v → has now.seen (eqb v) ≡ true) × ((i j v : ℕ) → i < j → j + length now.x-iterator < length now.xs.now → get_elem? now.xs.now i ≡ Some v → get_elem? now.xs.now j ≢ Some v); `seen_step` of Rattle.std.specs.Lemmas.Lookups is the step that keeps it, see https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/LOOP-PROOFS.md
help: to answer `has_duplicate-returns-clause-no` by hand, if it is true, paste this at the end of proofs/Lib.antt. `grind_qf` is a first try and may fail:
  -- these two lines go at the top of the file, once:
  from RattleGenerated.Prelude use ThisTarget
  mod proofs ⦃this_target : ThisTarget⦄ where

  from Rattle.has_duplicate.crate.needs use has_duplicate-returns-clause-no-goal
  -- known.this-call : ThisCall
  -- known.args : { xs : slice-RefSlice-Value ℕ; }
  -- known.target : Target
  -- known.target-width : address_space target ≡ 2 ^ usize_bits
  -- known.ranges : { xs-length : (2 * (length args.xs.now)) < (address_space target); xs-items : EachItem ℕ (λ item. item < (2 ^ 32)) args.xs.now; }
  -- known.new-seen : { result : collections-hash_set-HashSet-Value ℕ hash-build-FoldState-Value; ensures : { value : ⟦specs.hashed.IsEmptySet result⟧ w...
  -- known.into_iter : { result : slice-iter-Iter-Value ℕ; ensures : { value : ⟦into_iter_gives self result⟧ where self = args.xs, result = into_iter.re...
  -- known.loop-x : { seen : collections-hash_set-HashSet-Value ℕ hash-build-FoldState-Value; x-iterator : slice-iter-Iter-Value ℕ; invariant : ⊤; }
  -- known.borrow-next : { new : slice-iter-Iter-Value ℕ; }
  -- known.next : { result : option-Option-Value (RefValue ℕ); ensures : { value : ⟦next_gives self.old result self.new⟧ where self = { old = loop-x.x-i...
  -- known.in-None : { is : next.result ≡ option-Option-make-None (RefValue ℕ); }
  -- known.drop-x-iterator : ⟦dropped self⟧ where self = borrow-next.new
  -- and 1 more lines, above
  -- to show: ⟦result ≡ false → (i j v : ℕ) → i < j → item_at xs.now i ≡ Some v → item_at xs.now j ≢ Some v⟧ where xs = args.xs, result = false
  pub has_duplicate-returns-clause-no {𝓁} : has_duplicate-returns-clause-no-goal {𝓁}
  has_duplicate-returns-clause-no known = grind_qf
error: the proof of `has_duplicate` failed, so nothing is proved
```

After `i` turns the set holds the first `i` elements, and no two of those are equal. The invariant says just that. `seen_step` of the library is the step from one turn to the next, so the one goal that is left takes a few lines.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.has_duplicate.crate.given use has_duplicate-given
from RattleGenerated.Prelude use Some, drop, eqb, length, true, ℕ, ◌+◌, ◌-◌, ◌<◌, ◌≡◌, ◌≢◌, ◌≤◌
from native.List use get_elem?
from Rattle.std.specs.Collections.Hashed use has

abbrev pub has_duplicate {𝓁} : has_duplicate-given {𝓁, _}
has_duplicate = record {
  loop-x = λ now. (length now.x-iterator ≤ length now.xs.now)
    × (now.x-iterator ≡ drop (length now.xs.now - length now.x-iterator) now.xs.now)
    × ((i v : ℕ) → i + length now.x-iterator < length now.xs.now → get_elem? now.xs.now i ≡ Some v → has now.seen (eqb v) ≡ true)
    × ((i j v : ℕ) → i < j → j + length now.x-iterator < length now.xs.now
        → get_elem? now.xs.now i ≡ Some v → get_elem? now.xs.now j ≢ Some v);
}
```

`proofs/Lib.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Rattle.core.specs.Lemmas.Auto use auto
from Rattle.has_duplicate.crate.needs use has_duplicate-loop-x-preserved-goal
from Prim.Native.Nat use suc, ℕ, ◌+◌, ◌-◌, ◌≤◌
from Rattle.core.specs.Lemmas.Loops use get_elem?-drop
from Rattle.core.specs.Lemmas.Traits.Hash use default_hasher
from Rattle.std.specs.Lemmas.Lookups use seen_step, with_maps
from native.List use drop, drop-drop, length
from std.List use ◌∷◌
from std.Path use ap, sym, ◌∙◌, ◌≡◌

-- One more element: `seen_step` of the library.
pub has_duplicate-loop-x-preserved {𝓁} : has_duplicate-loop-x-preserved-goal {𝓁}
has_duplicate-loop-x-preserved known =
    let inv = known.loop-x.invariant in
    let added = known.insert.ensures.value default_hasher in
    let all = known.args.xs.now in
    let c = known.in-Some.field-0.now in
    let left = length known.borrow-next.new in
    let shape : known.loop-x.x-iterator ≡ c ∷ known.borrow-next.new = grind (known.next.ensures.value) in
    let long : suc left ≤ length all = grind (inv.0, ap length shape) in
    let from_here : drop (length all - suc left) all ≡ c ∷ known.borrow-next.new =
      grind (inv.1, shape, ap length shape) in
    let step = seen_step _ known.loop-x.seen known.borrow-insert.new all c left (λ a b. grind)
      added.1.members (grind (added.0)) (grind (get_elem?-drop all (length all - suc left) 0, from_here)) long
      (grind (inv.2, ap length shape)) (grind (inv.3, ap length shape)) in
    (grind (long), grind (drop-drop, from_here, long), step.0, step.1)

pub ruleset default_tactic = (auto, with_maps)
```

Run `cargo rattle prove` again:

```text
...
      Proved `has_duplicate` (5 steps, 5.4s) for x86_64-linux
...
```

## Sort, then search

No loop, and still a goal stays open: that a search of the sorted list which finds nothing says something of the list as it was.

```console
$ cargo rattle new --lib sorted_contains
$ cd sorted_contains
```

`src/lib.rt`:

```rust
ghost { from native.List use get_elem? as item_at };

/// Whether `key` is in the list.
pub fn sorted_contains(mut v: Vec<u32>, key: u32) -> bool
    ensures yes { result ≡ true → (i : ℕ) × item_at v i ≡ Some key }
    ensures no { result ≡ false → (i : ℕ) → item_at v i ≢ Some key }
{
    v.sort();
    v.binary_search(&key).is_ok()
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 1 goal not proved (each is above, with the facts that it may use):
  src/lib.rt:9  sorted_contains-returns-clause-no : ⟦result ≡ false → (i : ℕ) → item_at v i ≢ Some key⟧ where v = args.v, key = args.key, result = is_ok.result
help: `binary_search` speaks of the sorted list. That what it does not find stood nowhere before the sort is `absent_after_sort` of Rattle.core.specs.Lemmas.Lists, see https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/LOOP-PROOFS.md#sort-then-search
help: to answer `sorted_contains-returns-clause-no` by hand, if it is true, paste this at the end of proofs/Lib.antt. `grind_qf` is a first try and may fail:
  -- these two lines go at the top of the file, once:
  from RattleGenerated.Prelude use ThisTarget
  mod proofs ⦃this_target : ThisTarget⦄ where

  from Rattle.sorted_contains.crate.needs use sorted_contains-returns-clause-no-goal
  -- known.this-call : ThisCall
  -- known.args : { v : vec-Vec-Value ℕ alloc-Global-Value; key : ℕ; }
  -- known.target : Target
  -- known.target-width : address_space target ≡ 2 ^ usize_bits
  -- known.ranges : { v-facts : vec-Vec-facts ℕ alloc-Global-Value target (λ item. item < (2 ^ 32)) (λ item. NoFact) args.v; key : args.key < (2 ^ 32); }
  -- known.borrow-deref_mut : { new : vec-Vec-Value ℕ alloc-Global-Value; }
  -- known.deref_mut : { result : slice-MutSlice-Value ℕ; ensures : ⟦before : Self-DerefSlice.has_elements self.old result.old; after : Self-DerefSlice....
  -- known.sort : { result : ⊤; ensures : ⟦permutes : specs.sort.Permutes (Self-Sort.items self); moves : specs.sort.Moves (Self-Sort.items self); sorts...
  -- known.ranges-returned-v : { v-facts; }
  -- known.deref : { result : slice-RefSlice-Value ℕ; ensures : { value : ⟦has_elements self.now result.now⟧ where self = { now = borrow-deref_mut.new; ...
  -- known.binary_search : { result : result-Result-Value ℕ ℕ; ensures : ⟦in_bounds : elim result [ Ok index ↦ index < length self.now | Err index ↦ ind...
  -- known.is_ok : { result : Bool; ensures : { value : ⟦result ≡ elim self.now [ Ok _ ↦ true | Err _ ↦ false ]⟧ where self = { now = binary_search.resu...
  -- and 1 more lines, above
  -- to show: ⟦result ≡ false → (i : ℕ) → item_at v i ≢ Some key⟧ where v = args.v, key = args.key, result = is_ok.result
  pub sorted_contains-returns-clause-no {𝓁} : sorted_contains-returns-clause-no-goal {𝓁}
  sorted_contains-returns-clause-no known = grind_qf
error: the proof of `sorted_contains` failed, so nothing is proved
```

`binary_search` speaks of the sorted slice, and the contract speaks of the list before. `absent_after_sort` of the library joins what the two calls say: the sort moved the elements and lost none. The hand answer gives it those facts.

`proofs/Lib.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Rattle.core.specs.Lemmas.Auto use auto
from Rattle.sorted_contains.crate.needs use sorted_contains-returns-clause-no-goal
from Rattle.core.specs.Traits.Cmp use IsSorted, nat_cmp
from std.List use Permᴰ
from Rattle.core.specs.Lemmas.Lists use absent_after_sort
from Rattle.core.specs.Lemmas.Traits.Cmp use equals_itself, nat_total
from std.Path use subst, sym, ◌≡◌

pub sorted_contains-returns-clause-no {𝓁} : sorted_contains-returns-clause-no-goal {𝓁}
sorted_contains-returns-clause-no known missed =
    let was : known.deref_mut.result.old ≡ known.args.v = grind (known.deref_mut.ensures.before) in
    let now : known.deref_mut.result.new ≡ known.deref.result.now =
      grind (known.deref_mut.ensures.after, known.deref.ensures.value) in
    absent_after_sort known.binary_search.result
      (subst (λ it. Permᴰ it known.deref.result.now) was
        (subst (λ it. Permᴰ known.deref_mut.result.old it) now known.sort.ensures.moves))
      known.binary_search.ensures.finds
      (subst (λ it. IsSorted nat_cmp it) now known.sort.ensures.sorts.0)
      (equals_itself nat_total known.args.key)
      (grind (missed, known.is_ok.ensures.value))

pub ruleset default_tactic = (auto)
```

Run `cargo rattle prove` again:

```text
...
      Proved `sorted_contains` (5 steps, 3.4s) for x86_64-linux
...
```

## Turn a list around

Swapping from both ends inwards reverses the list. After the loop nothing is known of what it changed, so the invariant has to say how far the two ends have come.

```console
$ cargo rattle new --lib reverse_in_place
$ cd reverse_in_place
```

`src/lib.rt`:

```rust
ghost { from std.List use reverse };

pub fn reverse_in_place(v: &mut Vec<u32>)
    ensures { v.new ≡ reverse v.old }
{
    let n = v.len();
    for i in 0..n / 2 {
        v.swap(i, n - 1 - i);
    }
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 1 goal not proved (each is above, with the facts that it may use):
  src/lib.rt:9  reverse_in_place-returns : ⟦v.new ≡ reverse v.old⟧ where v = args.v
      fails at v.new = [1, 0], v.old = [1, 0], now.i = 1, now.v.len() = 2, len-n.result = 2, usize::BITS = 32
help: `reverse_in_place` has a loop with no invariant (`i`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo rattle prove --fill`, which guesses some and writes them only if all is then proved
help: `loop-i` swaps the two ends inwards. A proposal, to check with `prove`, for the record in proofs/Invariants.antt: loop-i = λ now. Mirrored now.i now.v-initial.old now.v.old; `Mirrored` comes from Rattle.core.specs.Lemmas.Loops, and `mirrored_step` keeps it and `mirrored_reverse` ends it, see https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/LOOP-PROOFS.md#turn-a-list-around
error: the proof of `reverse_in_place` failed, so nothing is proved
```

`Mirrored i old now` of the library says that the first `i` and the last `i` elements have changed places and the rest has not moved. `mirrored_none` starts it, `mirrored_step` carries it over one `swap`, and `mirrored_reverse` turns it into `reverse` once the two ends meet. The hand answers give the two lemmas their facts.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.reverse_in_place.crate.given use reverse_in_place-given
from Rattle.core.specs.Lemmas.Loops use Mirrored

abbrev pub reverse_in_place {𝓁} : reverse_in_place-given {𝓁, _}
reverse_in_place = record {
  loop-i = λ now. Mirrored now.i now.v-initial.old now.v.old;
}
```

`proofs/Lib.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Prim.Native.Nat use ◌-◌
from Rattle.core.specs.Lemmas.Auto use auto
from Rattle.core.specs.Lemmas.Loops use mirrored_none, mirrored_reverse, mirrored_step
from Rattle.reverse_in_place.crate.needs use reverse_in_place-loop-i-preserved-goal, reverse_in_place-returns-goal
from std.Path use ◌∙◌

pub ruleset default_tactic = (auto, mirrored_none)

-- One turn: the swap mirrors the next element at each end.
pub reverse_in_place-loop-i-preserved {𝓁} : reverse_in_place-loop-i-preserved-goal {𝓁}
reverse_in_place-loop-i-preserved known =
    let n = known.len-n.result in
    let i = known.loop-i.i in
    let step = mirrored_step i ((n - 1) - i) known.deref_mut.result known.loop-i.invariant
      (grind (known.deref_mut.ensures.before)) (grind (known.len-n.ensures.value, known.loop-i-test.is))
      (grind (known.loop-i-test.is)) known.swap.ensures.value in
    grind (step, known.deref_mut.ensures.after, known.loop-i-test.is, known.len-n.range)

-- After the loop the two ends have met.
pub reverse_in_place-returns {𝓁} : reverse_in_place-returns-goal {𝓁}
reverse_in_place-returns known =
    let done = mirrored_reverse known.loop-i.i known.loop-i.invariant
      (grind (known.len-n.ensures.value, known.loop-i-test.is)) in
    known.end-v ∙ done
```

Run `cargo rattle prove` again:

```text
...
      Proved `reverse_in_place` (5 steps, 13.3s) for x86_64-linux
...
```

## An average

The average of values that are at most 100 is at most 100. That needs one thing of the loop: the sum is at most 100 for each element so far.

```console
$ cargo rattle new --lib average
$ cd average
```

`src/lib.rt`:

```rust
ghost { from native.List use get_elem? as item_at };

pub fn average(xs: &[u32]) -> u32
    requires { (i x : ℕ) → item_at xs.now i ≡ Some x → x ≤ 100 }
    ensures { result ≤ 100 }
{
    if xs.is_empty() {
        return 0;
    }
    let mut sum: u64 = 0;
    for &x in xs {
        sum = sum.saturating_add(x as u64);
    }
    (sum / xs.len() as u64) as u32
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 2 goals not proved (each is above, with the facts that it may use):
  src/lib.rt:14  average-cast-result-2 : (loop-x.sum / len.result) < (2 ^ 32)
      fails at now.sum = 4294967296, now.x-iterator = [], len.result = 1, next.result = None, borrow-next.new = [], is_empty.result = false
  src/lib.rt:14  average-returns : ⟦result ≤ 100⟧ where result = loop-x.sum / len.result
      fails at now.sum = 101, now.x-iterator = [], len.result = 1, next.result = None, borrow-next.new = [], is_empty.result = false
help: `average` has a loop with no invariant (`x`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo rattle prove --fill`, which guesses some and writes them only if all is then proved
help: `loop-x` adds up a list whose elements `requires` bounds. A proposal, to check with `prove`, for the record in proofs/Invariants.antt: loop-x = λ now. Walked now.x-iterator now.xs.now × (now.sum ≤ 100 * (length now.xs.now - length now.x-iterator)); `Walked` comes from Rattle.core.specs.Lemmas.Loops, and `walked_next` takes one element off `Walked`, see https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/LOOP-PROOFS.md#an-average
error: the proof of `average` failed, so nothing is proved
```

`Walked rest all` says that what the iterator has left is the end of the list, and `walked_next` takes one element off it and says which element of `xs` it is, so that `requires` applies. `saturating_add` never gives more than the true sum, so the bound holds whether or not the sum saturates. It says nothing about the average being exact: that would need the sum to stay below the top of `u64`.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.average.crate.given use average-given
from RattleGenerated.Prelude use length, ◌*◌, ◌-◌, ◌≤◌
from Rattle.core.specs.Lemmas.Loops use Walked

abbrev pub average {𝓁} : average-given {𝓁, _}
average = record {
  -- The sum is at most 100 for each element that was walked. `saturating_add` can only make it smaller.
  loop-x = λ now. Walked now.x-iterator now.xs.now
    × (now.sum ≤ 100 * (length now.xs.now - length now.x-iterator));
}
```

`proofs/Lib.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Prim.Native.Nat use ◌≤◌
from Rattle.core.specs.Lemmas.Auto use auto
from Rattle.core.specs.Lemmas.Loops use walked_next, walked_none
from Rattle.average.crate.needs use average-loop-x-preserved-goal
from std.List use ◌∷◌
from std.Path use ap, ◌≡◌
from native.List use length

pub ruleset default_tactic = (auto, walked_none)

pub average-loop-x-preserved {𝓁} : average-loop-x-preserved-goal {𝓁}
average-loop-x-preserved known =
    let x = known.in-Some.field-0.now in
    let rest = known.borrow-next.new in
    let shape : known.loop-x.x-iterator ≡ x ∷ rest = grind (known.next.ensures.value) in
    -- `x` is an element of `xs`, so `requires` bounds it.
    let step = walked_next x rest known.args.xs.now (grind (known.loop-x.invariant.0, shape)) in
    let small : x ≤ 100 = known.requires _ x step.0 in
    (step.1, grind (known.loop-x.invariant.1, ap length shape, step.1, small, known.saturating_add-sum.ensures.bounds))
```

Run `cargo rattle prove` again:

```text
...
      Proved `average` (5 steps, 11.2s) for x86_64-linux
...
```

## A sum that stays under a bound

At most 1000 bytes add up to at most 255000. Here no `requires` speaks of the elements: a byte is at most 255 by its type.

```console
$ cargo rattle new --lib total_bytes
$ cd total_bytes
```

`src/lib.rt`:

```rust
pub fn total(bytes: &[u8]) -> u64
    requires { length bytes.now ≤ 1000 }
    ensures { result ≤ 255000 }
{
    let mut sum: u64 = 0;
    for &x in bytes {
        sum += x as u64;
    }
    sum
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 2 goals not proved (each is above, with the facts that it may use):
  src/lib.rt:7  total-overflow_add-sum : (loop-x.sum + in-Some.field-0.now) < (2 ^ 64)
      fails at bytes.now.len() = 0, now.sum = 18446744073709551615, now.x-iterator = [1], in-Some.field-0.now = 1, next.result = Some({ now: 1 }), usize::BITS = 32
  src/lib.rt:9  total-returns : ⟦result ≤ 255000⟧ where result = loop-x.sum
      fails at bytes.now.len() = 0, now.sum = 255001, now.x-iterator = [], next.result = None, borrow-next.new = [], usize::BITS = 32
help: `total` has a loop with no invariant (`x`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo rattle prove --fill`, which guesses some and writes them only if all is then proved
error: the proof of `total_bytes` failed, so nothing is proved
...
```

The two goals ask the same thing of the loop: how large can `sum` be? A bound on the sum so far is not enough, since it has to stay true when one more byte is added. Say instead that even if every byte that is left is 255, the total stays in bounds: each turn takes one byte from what is left and adds at most 255 to `sum`.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.total_bytes.crate.given use total-given
from Prim.Native.Nat use ◌+◌, ◌*◌, ◌≤◌
from native.List use length

abbrev pub total {𝓁} : total-given {𝓁, _}
total = record {
  loop-x = λ now. now.sum + 255 * length now.x-iterator ≤ 255 * length now.bytes.now;
}
```

`proofs/Lib.antt` is the one that `new` wrote. Run `cargo rattle prove` again:

```text
...
      Proved `total_bytes` (5 steps, 5.1s) for x86_64-linux
...
```

## Count the ones

The number of bits of a `u32` that are 1 is at most 32. It also has to be shown that the count never overflows.

```console
$ cargo rattle new --lib bits
$ cd bits
```

`src/lib.rt`:

```rust
pub fn ones(mut x: u32) -> u32
    ensures { result ≤ 32 }
{
    let mut count = 0;
    while x != 0 {
        count += x & 1;
        x >>= 1;
    }
    count
}
```

With nothing else, `cargo rattle prove` ends like this:

```text
...
open: 2 goals not proved (each is above, with the facts that it may use):
  src/lib.rt:6  ones-overflow_add-count : (loop-x.count + (bit_and loop-x.x 1)) < (2 ^ 32)
      fails at x = 0, now.count = 4294967295, now.x = 1
  src/lib.rt:9  ones-returns : ⟦result ≤ 32⟧ where result = loop-x.count
      fails at x = 0, now.count = 33, now.x = 0
help: `ones` has a loop with no invariant (`x`), and after a loop little is known of what it changed. Give one in proofs/Invariants.antt, as shown above, or try `cargo rattle prove --fill`, which guesses some and writes them only if all is then proved
help: `loop-x` counts bits while it halves. A proposal, to check with `prove`, for the record in proofs/Invariants.antt: loop-x = λ now. (now.x + 1) * 2 ^ now.count ≤ 2 ^ 32; with `halving` of Rattle.core.specs.Lemmas.Loops as the default tactic, see https://github.com/rattle-foundation/rattle/blob/main/rattle/docs/LOOP-PROOFS.md#count-the-ones
error: the proof of `bits` failed, so nothing is proved
```

Each turn halves `x` and adds at most 1 to `count`, so `(x + 1) * 2 ^ count` never grows. At the start it is at most `2 ^ 32`. `halve_step` and `count_below` of the library do the rest, and the rule set `halving` holds both.

`proofs/Invariants.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Rattle.bits.crate.given use ones-given
from RattleGenerated.Prelude use ◌*◌, ◌+◌, ◌^◌, ◌≤◌

abbrev pub ones {𝓁} : ones-given {𝓁, _}
ones = record {
  -- `x` has fewer than `32 - count` bits left, written as a product.
  loop-x = λ now. (now.x + 1) * 2 ^ now.count ≤ 2 ^ 32;
}
```

`proofs/Lib.antt`:

```text
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

pub from Rattle.core.specs.Lemmas.Loops use halving as default_tactic
```

Run `cargo rattle prove` again:

```text
...
      Proved `bits` (5 steps, 4.6s) for x86_64-linux
...
```

## For a loop of your own

| The loop | What the invariant says | Rule set of `Rattle.core.specs.Lemmas.Loops` |
|---|---|---|
| compares two lists from the start | the parts walked so far are equal: `take i a ≡ take i b` | `prefixes` |
| walks `windows(n)`, or what is left of a list | how long a piece is, and that the rest is `drop k xs` | `windows` |
| grows or shrinks a `Vec` | what is true of each element, and how long it can be | `pushes` |
| puts each element into a set and stops at a repeat | the set holds what was walked, and none of it twice | `seen_step` of `Rattle.std.specs.Lemmas.Lookups` |
| closes in from both ends | `lo + hi + 1 ≡ length s`, and what was compared so far | none |
| adds one element for each step of its indexes | `length out ≡ i + j`, and each index within its slice | none |
| swaps from both ends inwards | the first `i` and last `i` have changed places: `Mirrored i old now` | `mirrored_step`, `mirrored_reverse` |
| adds up a list whose elements are bounded | what is left is the end of the list, and `sum ≤ bound * walked` | `walked_next` |
| halves a number and counts its bits | `(x + 1) * 2 ^ count ≤ 2 ^ bits` | `halving` |
| counts or sums in a map | a bound on each value, by the elements walked so far | `with_maps` of `Rattle.std.specs.Lemmas.Lookups`, and its lemma `count_step` |
| moves the elements of a list about | which part is in order already, and `Perm` with the list as it was | none: the lemmas are about your own words |

A rule set is a list of laws that the default tactic may use. To take one, `proofs/Lib.antt` needs the one line that `sorted_check` has above. `cargo rattle prove --fill` can guess some invariants for you.
