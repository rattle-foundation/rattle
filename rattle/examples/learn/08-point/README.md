# 8. Binary search

[`src/main.rt`](src/main.rt) finds where a key goes in sorted numbers, so that they stay sorted.

**What it promises.** For sorted input, the result `r` is at most the length. Every item before `r` is below `key`. The item at `r`, if there is one, is not below it.

**Why the proof needs what it needs.** Three facts are needed. First, the input is sorted: that is the `requires`, and `Sorted` is in [`specs/Lib.antt`](specs/Lib.antt). Second, the loop invariant in [`proofs/Invariants.antt`](proofs/Invariants.antt) has four parts: `low ≤ high ≤ length`, the items before `low` are below `key`, and the item at `high` is not. When `low` meets `high` they are the promise. Third, the measure `high - low` shows that the loop ends. When `items[mid]` is below `key`, sortedness gives the same for everything before `mid`.

**Make it fail.** Set `low = mid` where it should be `mid + 1`. The range may then stop shrinking.

<!-- replace: src/main.rt :: low = mid + 1; => low = mid; -->
```console
$ cargo rattle prove
error: `insertion_point` has goals that its tactic doesn't prove
    goal loop-low-smaller, line 13 : (insertion_point.loop-low-measure…
error: the theorem of `point` failed, so nothing is proved
```

**Exercise.** Write `contains(items, key)` on top of it, and promise both answers.

<!-- solution: solutions/08-point -->
[Solution](../solutions/08-point/src/main.rt)
