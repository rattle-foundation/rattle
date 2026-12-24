# 6. A state that cannot be reached

[`src/main.rt`](src/main.rt) is a door that opens, closes, locks and unlocks. The bad state is a door that is open and locked at once.

**What it promises.** `run` takes any list of events, in any order and of any length. The door that it returns is never open and locked.

**Why the proof needs what it needs.** The proof is an induction, and the loop does it. `step` says: if the door is good before, it is good after. It needs that as a `requires`, because without it a bad door could come in. In [`proofs/Invariants.antt`](proofs/Invariants.antt), the loop invariant says that the door is good at every turn. It is the same sentence as the contract of `step`. A good door at the start is the base case. Each turn is the step.

**Make it fail.** Let `Lock` lock the door even when it is open.

<!-- replace: src/main.rt :: if door.open { door } else { Door { locked: true, ..door } } => Door { locked: true, ..door } -->
```console
$ cargo rattle prove
error: `step` has goals that its tactic doesn't prove
    goal returns, line 26 : ⟦result.open ≡ true → result.locked ≡ false⟧ where result = match-event.value
      -- `known.match-event.value.open` = `std.Bool.true`, `known.args.door.locked` = `std.Bool.false`, `known.args.door.open` = `std.Bool.true`, `known.args.event` = `Rattle.door.types.Lock`
```

The checker names the event, `Lock`, and the door that it breaks.

**Exercise.** Add an event `Toggle`. It opens a closed door that is not locked, and closes an open one.

<!-- solution: solutions/06-door -->
[Solution](../solutions/06-door/src/main.rt)
