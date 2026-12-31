# Ten small proofs

Start here after [your first proof](../../docs/FIRST-PROOF.md). Each of the ten packages teaches one idea, takes a few minutes, and proves with `cargo rattle prove`. They go from easy to harder, and each one adds one idea to what the ones before it used.

To work on one, copy its folder out of the repository, `cd` into it and run `cargo rattle prove`. This needs Linux, or Windows with a [package that has a proof kit](../../docs/windows.md#cargo-rattle-prove-on-windows). It ends in `Proved`, and `target/prove/bin/NAME` runs the program on Linux. Each page says what is promised, why the proof needs what it needs, one change that makes the proof fail and what the checker then says, and one exercise. The answer to an exercise is in `solutions/`, in a package of its own.

| Package | The idea |
|---|---|
| [1. A product that cannot overflow](01-invoice/README.md) | `requires` keeps a `u32` product in range |
| [2. An Option that says when it is None](02-lookup/README.md) | A contract that is exact in both directions |
| [3. A loop and what stays true](03-newline/README.md) | A loop invariant, and a measure that shows the loop ends |
| [4. A type that cannot be wrong](04-span/README.md) | A struct invariant, so that `len` needs no check |
| [5. Two functions that undo each other](05-hex/README.md) | Encode and decode, and a branch that cannot happen |
| [6. A state that cannot be reached](06-door/README.md) | A state machine, and an invariant for every event list |
| [7. A parser that never panics](07-packet/README.md) | Do not trust a length field |
| [8. Binary search](08-point/README.md) | A sorted input, and an invariant with four parts |
| [9. A swap is a permutation](09-order/README.md) | `Perm`, and one library lemma that you answer by hand |
| [10. A Vec that stays sorted](10-log/README.md) | A lemma of your own, in the rule set |

After the ten, start a proof of your own with [the cart exercise](../programs/cart/README.md): an empty package, a function, its contract, and a bug that the tests miss. [The other small programs](../programs/README.md) put the ideas together, each with its tests and its contract.

The packages are small on purpose. A contract that proves is only as good as what it says, so read each one. Page 6, for one, does not promise that the door ever opens, and says so.

## What is checked

[`test_learn.py`](test_learn.py) keeps these pages true. Without a compiler, it checks that a program has at most 60 lines, a page at most 250 words and a proof at most 25 lines. With `RATTLE_COMPILER` set to an unpacked Linux package that has a `prove/` folder, it also proves each package and runs it, makes the change on its page and checks that the checker refuses it with the lines that the page shows, and proves each solution.

```console
$ python3 -B -m unittest discover -s rattle/examples/learn -v
$ RATTLE_COMPILER=$HOME/rattle-x86_64-linux python3 -B -m unittest discover -s rattle/examples/learn -v
```

The [reference](../../docs/REFERENCE.md) and the [`rattle` skill](../../../skills/rattle/SKILL.md) say more about each idea.
