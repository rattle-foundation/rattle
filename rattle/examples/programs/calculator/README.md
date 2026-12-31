# calculator

[`src/main.rt`](src/main.rt) is a pocket calculator on whole numbers: it starts at zero, adds, subtracts, multiplies and divides, one step after the other.

**The contract.** It answers exactly or not at all. `step` gives the answer of arithmetic if a `u32` holds it, and `None` if it is too large, below zero or divided by zero. `run` takes the steps in order, and one step without an answer ends the sum without one. [`specs/Lib.antt`](specs/Lib.antt) says what the right answer is. Nothing wraps round and nothing panics.

**The proof.** [`proofs/Invariants.antt`](proofs/Invariants.antt) says what stays true in the loop: the steps still to come, worked from the total so far, give what all the steps give. `proofs/Lib.antt` needs nothing but the default tactic.

```console
$ cargo rattle test     # the example tests; proves nothing
$ cargo rattle run      # proves nothing
$ cargo rattle prove    # ends in ``Proved `calculator` ``
```

**A mistake that the tests miss.** `Op::Add(x) => Some(total.wrapping_add(x))` looks like a safe way to never panic. All three tests still pass, and 4,294,967,295 + 1 is 0. `cargo rattle prove` refuses it: `step` then says `Some(0)` where the contract says `None`.

**Not covered.** Negative numbers, fractions, brackets and the order of `*` before `+`, reading the steps from a user, what `main` prints.
