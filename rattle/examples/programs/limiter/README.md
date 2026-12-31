# limiter

[`src/main.rt`](src/main.rt) is a rate limiter: `allow` says whether a request may pass, and lets at most 3 through in any 60 seconds.

**The contract.** No 60 seconds, wherever they begin, ever hold more than 3 of the noted requests (`calm`). `true` means that the request was noted (`noted`), `false` that the list did not change (`refused`). A request passes if fewer than 3 noted ones are less than 60 seconds old and the clock has not gone back (`accepts`), so refusing everything does not pass. [`specs/Lib.antt`](specs/Lib.antt) says what these mean.

**The proof.** `cargo rattle prove` ends in ``Proved `limiter` ``. The loop's invariant in [`proofs/Invariants.antt`](proofs/Invariants.antt) says what has been counted so far. The lemma `calm-push` in [`proofs/Lib.antt`](proofs/Lib.antt) says why one more request is fine: a window that reaches it holds no more of the earlier ones than were just counted.

**A mistake that the tests miss.** It is tempting to count the requests of the same clock minute:

```rust
if time / WINDOW == earlier / WINDOW {
```

All three tests still pass. But three requests at second 59 and three more at second 60 are all let through, six in two seconds. `cargo rattle prove` refuses `allow`.

**Not covered.** The log only grows: nothing drops old times. The list is trusted to come from `allow`, since a caller without a proof can pass any list. Where the time comes from, several threads or several machines, and what `main` prints.
