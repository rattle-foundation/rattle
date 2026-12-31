# bookings

[`src/main.rt`](src/main.rt) keeps the bookings of one room. `book` takes a slot of minutes if it is free.

**The contract.** `book` says `true` exactly if the request has at least one minute and none in common with a booking (`accepts`, `only_free`), so refusing everything does not pass, and neither does taking an empty or reversed request. `true` means that the request is at the end of the list (`added`), `false` that the list did not change (`refused`). After the call no two bookings share a minute (`apart`). It asks that the list has no clash before the call; [`specs/Lib.antt`](specs/Lib.antt) says what that means.

**The proof.** `cargo rattle prove` ends in ``Proved `bookings` ``. The loop's invariant in [`proofs/Invariants.antt`](proofs/Invariants.antt) says that every booking seen so far is apart from the request. The lemma `noclash-push` in [`proofs/Lib.antt`](proofs/Lib.antt) says that such a request can be added at the end. `main` books in a loop, so it has an invariant too: the list stays free of clashes.

**A mistake that the tests miss.** It is natural to call two slots clashing when the request starts or ends inside a booking:

```rust
if (other.start <= request.start && request.start < other.stop)
    || (other.start < request.stop && request.stop <= other.stop) {
```

All five tests still pass: they overlap at either side, repeat a slot, put one inside it and let two touch. But a request that *contains* a booking starts before it and ends after it, so it is taken, and the room is booked twice. `apart` does not hold for such a list, and `cargo rattle prove` refuses `book`. The invariant says that every booking seen so far is apart from the request, and the new test does not show that:

```console
$ cargo rattle prove
summary: src/main.rt:31: `book`: the proof did not show that the invariant of loop `i` still holds after a turn.
error: `book` has goals that its tactic doesn't prove
    goal loop-i-preserved, line 31 : book.loop-i { this-call = this-call; args = args; …
error: the proof of `bookings` with its tests failed, so nothing is proved
```

**Not covered.** More than one room, removing a booking, days, time zones, what `main` prints. The list is trusted to come from `book`: a caller without a proof can pass any list.
