# 2. An Option that says when it is None

[`src/main.rt`](src/main.rt) reads a value out of a slice, and answers `None` when there is none.

**What it promises.** `result ≡ get_elem? readings.now index`. The function `get_elem?` is the list's own lookup. It gives `Some v` when there is a `v` at that place, and `None` when there is not. So `reading` answers `Some` exactly when `index` is in range, and it gives the right element. It never panics.

**Why the proof needs what it needs.** `readings[index]` carries a goal: the index must be in range. The `if` supplies it. The `None` side needs one more fact: a list has nothing past its end. `proofs/Lib.antt` adds the rule set `elements`, which knows it.

**Make it fail.** Test `index <= readings.len()`. Then `readings[readings.len()]` is a bad index.

<!-- replace: src/main.rt :: index < readings.len() => index <= readings.len() -->
```console
$ cargo rattle prove
error: `reading` has goals that its tactic doesn't prove
    goal in_bounds-readings, line 9 : args.index < (length args.readings.now)
error: the theorem of `lookup` failed, so nothing is proved
```

**Exercise.** Write `reading_or(readings, index, default)`. It returns the reading, or `default` if there is none. Promise both cases.

<!-- solution: solutions/02-lookup -->
[Solution](../solutions/02-lookup/src/main.rt)
