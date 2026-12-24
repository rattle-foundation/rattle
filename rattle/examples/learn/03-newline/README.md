# 3. A loop and what stays true

[`src/main.rt`](src/main.rt) finds the first newline in some bytes.

**What it promises.** Three things, one clause each. `found`: the byte at the place it returns is a newline (10). `first`: no byte before that place is a newline. `none`: if it returns `None`, there is no newline at all.

**Why the proof needs what it needs.** The checker does not know how often a loop runs, so it needs a fact that is true at every turn. [`proofs/Invariants.antt`](proofs/Invariants.antt) gives it: `i` is within the data, and no byte before `i` is a newline. When the loop returns, `found` and `first` follow from it. When the loop ends, `i` is at the end, and `none` follows. The measure `length now.data - now.i` counts the bytes left. It shrinks at each turn, so the loop ends.

**Make it fail.** Step by two. Now the loop skips a byte, and the invariant cannot be kept.

<!-- replace: src/main.rt :: i += 1; => i += 2; -->
```console
$ cargo rattle prove
error: `first_newline` has goals that its tactic doesn't prove
    goal loop-i-preserved, line 11 : first_newline.loop-i…
error: the theorem of `newline` failed, so nothing is proved
```

**Exercise.** Make the byte a parameter: `first_byte(data, needle)`.

<!-- solution: solutions/03-newline -->
[Solution](../solutions/03-newline/src/main.rt)
