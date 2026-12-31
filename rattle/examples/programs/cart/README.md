# cart

The bill of a shopping cart in cents: the sum of the prices, plus 499 for shipping. From 50 euros on, shipping is free.

This is the exercise after [the ten small proofs](../../learn/README.md): start a proof of your own, from an empty package. This folder holds the answer.

The proof needs Linux, since Windows cannot prove yet. `test`, `run` and `build` work on Windows too.

**1. The package.** Run `cargo rattle new cart` and `cd cart`. Replace `src/main.rt` with [`src/main.rt`](src/main.rt), but write `total > 5_000` where it says `total >= 5_000`. That is the bug. The three tests in the file still pass:

```console
$ cargo rattle test
```

**2. The words.** The contract speaks of the sum of the prices, which Rust has no word for. Write it in [`specs/Lib.antt`](specs/Lib.antt). The `requires` and the two `ensures` in `src/main.rt` use it.

**3. The first run.** `cargo rattle prove` says that it did not show that a `+` stays in range, and lists three open goals. The function has a loop, and the checker knows nothing about it yet.

**4. The invariant.** Write [`proofs/Invariants.antt`](proofs/Invariants.antt): what was added plus what is left is the sum, and `total` stays small. Prove again. One goal is left, with values at which it fails:

```console
$ cargo rattle prove
...
open: 1 goal not proved (each is above, with the facts that it may use):
  src/main.rt:23  bill-returns-clause-free : ⟦5_000 ≤ specs.sum prices.now → result ≡ specs.sum prices.now⟧ where prices = args.prices, result = if-total-gt5000.value
      fails at prices.now = [5000], now.total = 5000, now.price-iterator = [], result = 5499, next.result = None, borrow-next.new = []
...
```

A cart of exactly 5,000 cents pays shipping, and no test had one.

**5. The fix.** Write `>=` again. `cargo rattle prove` says ``Proved `cart` ``.

## For code of your own

1. `cargo rattle new NAME`, and put one function into `src/`.
2. Write what it must do: `requires` for what it may assume, `ensures` for what it gives back. A word that you miss goes into `specs/`.
3. `cargo rattle prove`. Read the `summary:` line, then the values under `open:`.
4. For each loop, say in `proofs/Invariants.antt` what is true at every turn.

A proof says that the code meets the contract. Whether the contract says what you want is for you to read.
