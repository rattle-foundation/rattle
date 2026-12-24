# 10. A Vec that stays sorted

[`src/main.rt`](src/main.rt) keeps a log of times. `record` adds a time only if the log stays in order.

**What it promises.** If the log is sorted before, it is sorted after. `added`: when `record` returns `true`, the log is the old log with the time at the end. `refused`: when it returns `false`, the log has not changed.

**Why the proof needs what it needs.** `Sorted` is a statement about every pair of places, and the tactic cannot see that a last place keeps it. So you prove that once, as a lemma. `sorted-push` in [`proofs/Lib.antt`](proofs/Lib.antt) says: if the log is sorted and its last item is at most `t`, then the log with `t` appended is sorted. For two old places it uses the old log. For the new place it uses the last old one. The lemma is in the rule set, so the tactic uses it for the goal. This is the usual way to go on when a goal is true and the tactic cannot see it.

**Make it fail.** Accept a time that is below the last one.

<!-- replace: src/main.rt :: last <= time => last >= time -->
```console
$ cargo rattle prove
error: `record` has goals that its tactic doesn't prove
    goal returns, line 16 : ⟦specs.Sorted log.new⟧ where log = args.log
error: the theorem of `log` failed, so nothing is proved
```

**Exercise.** Promise that a log never gets shorter.

<!-- solution: solutions/10-log -->
[Solution](../solutions/10-log/src/main.rt)
