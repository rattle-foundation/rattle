# highscores

[`src/main.rt`](src/main.rt) keeps a high score list: a new score goes to its place, and the best three stay.

**The contract.** After `enter`, the list is the first three of: the old list with the score put before the first smaller one (`specs.insert`). So it has at most three entries. If it was sorted, best first, before, it still is (`specs.Falling`). `enter` asks nothing of its caller.

**The proof.** [`proofs/Invariants.antt`](proofs/Invariants.antt) says that the score belongs nowhere before the place that the search has reached. [`proofs/Lib.antt`](proofs/Lib.antt) has three facts by induction (the search may step over a score that is no smaller, a smaller score is where to stop, and past the end is the end) and the two goals that use them.

```console
$ cargo rattle test     # the example tests; proves nothing
$ cargo rattle run      # proves nothing
$ cargo rattle prove    # ends in ``Proved `highscores` ``
```

**A mistake that the tests miss.** Refusing a score that is already there, `if best.contains(&score) { return; }`, seems tidy. Both tests still pass, and two players with 70 points share one line. `cargo rattle prove` refuses it, since the contract keeps both.

**Not covered.** Names with the scores, saving them, another length than three, what `main` prints.
