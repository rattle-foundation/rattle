# Thirteen small programs

Start from one of these when you want more than a single function: each is a whole program with a contract about what its user cares about, its example tests, and the proof files that the contract needs. They come after [the ten small proofs](../learn/README.md).

| Program | What it does | The contract says |
|---|---|---|
| [`bookings`](bookings/README.md) | Books one room | No two bookings share a minute |
| [`ledger`](ledger/README.md) | Moves money between accounts | The sum of all balances stays what it was |
| [`wrap`](wrap/README.md) | A command-line tool that cuts long lines | No byte is lost, added or moved, and no piece is too long |
| [`cart`](cart/README.md) | The bill of a shopping cart | Shipping is free from 50 euros on, and not before |
| [`ring`](ring/README.md) | A queue in a fixed array | What comes out is what went in, in that order |
| [`limiter`](limiter/README.md) | A rate limiter | No 60 seconds hold more than 3 requests |
| [`cache`](cache/README.md) | A cache that forgets the least recently used entry | A hit gives the value put last, and there are never more than 3 entries |
| [`calculator`](calculator/README.md) | A pocket calculator | The answer is exact, or there is none |
| [`todo`](todo/README.md) | A to-do list | Ticking one task off changes no other |
| [`stats`](stats/README.md) | Lowest, highest and sum of readings | Both ends are readings, and none lies outside them |
| [`wordcount`](wordcount/README.md) | Counts the words of a text | The number is that of the places where a word starts |
| [`tictactoe`](tictactoe/README.md) | A board for noughts and crosses | A move takes an empty square and changes no other |
| [`highscores`](highscores/README.md) | A high score list | The new score goes to its place, and the first three stay |

[`cart`](cart/README.md) is also an exercise: build it from an empty package, and see the proof find a bug that the tests miss.

In a program's folder:

```console
$ cargo rattle test     # the example tests; proves nothing
$ cargo rattle run      # proves nothing
$ cargo rattle prove    # Linux, with the compiler package's proof kit
```

Without Cargo, write `cargo-rattle` for `cargo rattle`: it is the same program. `test` and `run` work on Linux and on Windows, and so does `build`. `prove` needs the compiler package's proof kit, and what it proves is the program for Linux. [On Windows](../../docs/windows.md#cargo-rattle-prove-on-windows) it runs where the package has a kit, and no proof covers the `.exe`. In one report the Linux package of Preview 4 worked inside WSL 2, on Windows 11 with Ubuntu 24.04.

A proof says that the code meets its contract. It does not say that the contract says enough, so read it. Each page names a mistake that the contract is there to refuse, and [`test_programs.py`](test_programs.py) makes each one. It also puts further wrong bodies in place, several for each program (a missing case, a swapped branch, an early return, a state that is not put back), and `prove` has to refuse them all; with a compiler that takes some minutes:

```console
$ python3 -B -m unittest discover -s rattle/examples/programs -v
$ RATTLE_COMPILER=$HOME/rattle-x86_64-linux python3 -B -m unittest discover -s rattle/examples/programs -v
```

`main`, which prints, is `#[unconfined]`: nothing is promised about what the programs print.
