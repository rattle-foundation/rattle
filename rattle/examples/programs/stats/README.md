# stats

[`src/main.rt`](src/main.rt) says of a list of readings which is the lowest, which is the highest and what they add up to.

**The contract.** `summary` gives `None` only for an empty list. Else no reading is below `low` or above `high`, both are readings of the list (not a number made up), and `sum` is the exact sum. It asks for at most 1,000 readings.

**The proof.** [`proofs/Invariants.antt`](proofs/Invariants.antt) says that the lowest and highest so far, taken on with what is left, are those of the whole list. [`proofs/Lib.antt`](proofs/Lib.antt) shows by induction that such a lowest is below every reading and is one of them, and the same for the highest.

```console
$ cargo rattle test     # the example tests; proves nothing
$ cargo rattle run      # proves nothing
$ cargo rattle prove    # ends in ``Proved `stats` ``
```

**A mistake that the tests miss.** A sensor writes 0 when it has nothing to say, so `if reading < low && reading != 0` seems sensible. Both tests still pass. `cargo rattle prove` refuses it, since `low` would no longer be below every reading. A list with gaps needs a contract that says so.

**Not covered.** Averages, fractions and negative readings, lists over 1,000, what `main` prints.
