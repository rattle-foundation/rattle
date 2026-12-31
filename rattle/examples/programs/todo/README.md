# todo

[`src/main.rt`](src/main.rt) is a to-do list: add a task, tick it off, count what is left. A task is a number and whether it is done.

**The contract.** `add` puts an open task at the end and leaves the others. `finish` says `true` exactly if there is a task at the place, then that task is done and keeps its number, and no other task changes (`specs.ticked`). `waiting` is the number of tasks that are not done.

**The proof.** [`proofs/Lib.antt`](proofs/Lib.antt) has two facts: ticking past the end changes nothing, and writing a task back as done is ticking it. [`proofs/Invariants.antt`](proofs/Invariants.antt) says that the tasks counted so far and those still to come are all of them.

```console
$ cargo rattle test     # the example tests; proves nothing
$ cargo rattle run      # proves nothing
$ cargo rattle prove    # ends in ``Proved `todo` ``
```

**A mistake that the tests miss.** Writing `let (number, _) = tasks[0];` for `tasks[place]` is a slip of the finger. Both tests still pass, since each has one task. With two, ticking the second one gives it the first one's number. `cargo rattle prove` refuses it.

**Not covered.** Names for the tasks, saving to a file, removing a task, what `main` prints.
