# 9. A swap is a permutation

[`src/main.rt`](src/main.rt) puts two readings in order, by swapping them if needed.

**What it promises.** Three clauses. `same`: `Perm readings.new readings.old`. A permutation has the same elements the same number of times, so nothing is lost and nothing is made up. `ordered`: afterwards, the reading at `low` is not above the one at `high`. `others`: every other reading stays where it was. `Perm` alone lets them move.

**Why the proof needs what it needs.** `swap` promises only that the new list is the old one with two places set. That this is a permutation is a fact about lists. The library has it as `swap_permutes`, and [`proofs/Lib.antt`](proofs/Lib.antt) uses it to answer the goal `same` by hand. The other two goals need no hand: the rule set has `at_set_same` and `at_set_other`, which say what a set place and the others hold.

**Make it fail.** Swap when the readings are already in order.

<!-- replace: src/main.rt :: readings[low] > readings[high] => readings[low] < readings[high] -->
```console
$ cargo rattle prove
error: `order` has goals that its tactic doesn't prove
    goal returns-clause-ordered, line 15 : ⟦(a b : ℕ) → get_elem? readings.new low…
error: the proof of `order` failed, so nothing is proved
```

`same` still proves. A swap, right or wrong, only moves elements.

**Exercise.** Write `swap_ends`, which swaps the first and last reading. Promise `same`, that each end now holds what the other end held, and that the readings between have not moved.

<!-- solution: solutions/09-order -->
[Solution](../solutions/09-order/src/main.rt)
