# tictactoe

[`src/main.rt`](src/main.rt) is the board of noughts and crosses: nine squares, a move that puts a mark on one of them, and the number of squares still empty.

**The contract.** `play` says `true` exactly if there is such a square and it is empty. Then that square holds the mark and every other one is as it was. Else the board does not change. `left` is the number of empty squares.

**The proof.** [`proofs/Invariants.antt`](proofs/Invariants.antt) says that the empty squares counted so far and those in the rest are all of them. For the loop that prints the rows, it says that each row has three squares: the pieces are three long, and what is left is a multiple of three. `proofs/Lib.antt` needs nothing but the default tactic.

```console
$ cargo rattle test     # the example tests; proves nothing
$ cargo rattle run      # proves nothing
$ cargo rattle prove    # ends in ``Proved `tictactoe` ``
```

**A mistake that the tests miss.** `board[square] == b'X'` for `board[square] != EMPTY` protects the first player's marks only. Both tests still pass, since neither plays on a taken square. `cargo rattle prove` refuses it: an `O` could be written over.

**Not covered.** Whose turn it is, who has won, which marks are allowed (a `.` is accepted and changes nothing), what `main` prints.
