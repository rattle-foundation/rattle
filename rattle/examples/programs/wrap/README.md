# wrap

A command-line tool: `wrap [-w N] FILE` prints a file with no line longer than N bytes (72 without `-w`). It reads its arguments with the stack's [`args`](../../../../stack/args/README.md), so it has `--help`, `--version` and errors that say what to write.

```console
$ cargo rattle run -- --width 14 input
```

`output` holds what this prints for [`input`](input).

**The contract** is on the library, [`src/lib.rt`](src/lib.rt). The pieces of `wrap`, one after the other, are the line (`kept`): no byte is lost, added or moved. Every piece but the last has exactly `width` bytes, and the last has at least one and at most `width` (`cut`). Together the two leave only one answer.

**The proof.** `cargo rattle prove` ends in ``Proved `args`, `wrap`, `wrap_main` `` and adds that the contracts of `args` were not checked. The loop's invariant says that the finished pieces, the current one and what is left make up the line. [`proofs/Lib.antt`](proofs/Lib.antt) has what adding one piece keeps.

**A mistake that it refuses.** Forget the last piece, the `push` after the loop. Then `kept` does not hold for any line that is not empty:

```console
$ cargo rattle prove
summary: src/lib.rt:27: `wrap`: the proof did not show that an `ensures` holds.
...
error: `wrap` has goals that its tactic doesn't prove
...
    goal returns-clause-kept, line 27 : ⟦specs.joined result ≡ line.now⟧ where line = args.line, result = loop-byte.pieces
...
error: the proof of `wrap` with its tests failed, so nothing is proved
...
```

**Not covered.** The program in [`src/main.rt`](src/main.rt): how it splits the file into lines, what it prints, how it reads the file and its arguments. It is in the Rust dialect, so `Proved` says of it, and of `args`, only that it has no undefined behavior. `args` is proved on its own, from `stack/args`; its contracts are not checked in this package's proof, which `cargo rattle prove` says in a note. It cuts bytes, not characters or words: a character of several bytes in UTF-8 can be cut in two.

**Elsewhere.** [`Rattle.json`](Rattle.json) finds `args` by a path from this folder to `stack/args`. If you copy the folder away, write the full path of your checkout there:

```json
"args": {"version": "0.1.0", "path": "/home/you/rattle/stack/args"}
```
