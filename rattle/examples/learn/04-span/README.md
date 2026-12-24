# 4. A type that cannot be wrong

[`src/main.rt`](src/main.rt) has a `Span`, the bytes from `start` up to `end`.

**What it promises.** A `Span` never has `end` below `start`. Whoever holds one can rely on it. So `len` subtracts with no check and no `requires`, and cannot underflow.

**Why the proof needs what it needs.** The `ghost` field `ordered` is the invariant. It exists only in proofs. Every function that makes or changes a `Span` gets a goal: `ordered` holds afterwards. `new` proves it with its `if`. `shrink` proves it with its `requires`. The `impl Model` says what contracts see of a `Span`: the pair `(start, end)`.

**Make it fail.** Let `new` skip the check.

<!-- replace: src/main.rt :: if start <= end { Some(Span { start, end }) } else { None } => Some(Span { start, end }) -->
```console
$ cargo rattle prove
error: `impl-Span-new` has goals that its tactic doesn't prove
    goal invariant_of-result, line 22 : Span-invariant-Span-as-written args.start args.end
      -- the invariant of `Span` is ⟦ordered : start ≤ end⟧
      -- at `known.args.start` = `1`, `known.args.end` = `0`
    goal returns-clause-refused, line 22 : ⟦end < start → result ≡ None⟧…
```

The checker found the values itself: start 1, end 0. A second goal is open too: `new` must return `None` when `end < start`.

**Exercise.** Add `grow(&mut self, by: u32)`, which moves `end` up. What must it require?

<!-- solution: solutions/04-span -->
[Solution](../solutions/04-span/src/main.rt)
