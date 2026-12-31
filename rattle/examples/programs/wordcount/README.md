# wordcount

[`src/main.rt`](src/main.rt) counts the words of a text. A word is a run of bytes with no space, tab, line feed or carriage return in it.

**The contract.** `words` gives the number of places where a word starts: a byte that is none of those four, and stands first or right after one of them (`specs.starts`). So it asks nothing of the text and counts each word once.

**The proof.** [`proofs/Invariants.antt`](proofs/Invariants.antt) says that the words counted so far and those that still start in the rest are all of them. `proofs/Lib.antt` needs nothing but the default tactic.

```console
$ cargo rattle test     # the example tests; proves nothing
$ cargo rattle run      # proves nothing
$ cargo rattle prove    # ends in ``Proved `wordcount` ``
```

**A mistake that the tests miss.** Leaving `|| byte == b'\t'` out of `is_space` is easy, and both tests still pass, since neither text has a tab. A file with tabs then has too few words. `cargo rattle prove` refuses it.

**Not covered.** Other kinds of space, such as a form feed or the spaces of Unicode, reading a file, what `main` prints.
