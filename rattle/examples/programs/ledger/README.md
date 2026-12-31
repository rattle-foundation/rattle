# ledger

[`src/main.rt`](src/main.rt) holds one balance in cents for each account and moves money between them.

**The contract.** The answer is `true` exactly if both accounts exist and the payer holds `amount`: then the transfer is done (`accepts`), and in no other case (`existing`, `covered`). `false` means that nothing changed (`refused`). After `true`, the payer has `amount` less and the payee `amount` more (`payer`, `payee`), no other account changed (`others`), and a transfer from an account to itself changed nothing (`itself`). In every case the sum of all balances stays what it was (`kept`), and so does the number of accounts. It asks that the sum is below 2^64, so that no balance can overflow.

**The proof.** `cargo rattle prove` ends in ``Proved `ledger` ``. [`proofs/Lib.antt`](proofs/Lib.antt) has two facts about sums (writing one balance changes the sum by the difference, and one balance is at most the sum) and one about lists: writing a balance and then the old one back changes nothing. [`proofs/Invariants.antt`](proofs/Invariants.antt) says that the sum stays below 2^64 while `main` makes its transfers.

**A mistake that the tests miss.** Reading both balances first looks tidy:

```rust
let source = balances[from];
let target = balances[to];
if source < amount {
    return false;
}
balances[from] = source - amount;
balances[to] = target + amount;
```

All four tests still pass: a normal transfer, the whole balance, too much, and an unknown account. But when `from` and `to` are the same account, the second write wins and the account gains `amount` from nothing. `kept` does not hold then, and that account could also pass 2^64:

```console
$ cargo rattle prove
summary: src/main.rt:44: `transfer`: the proof did not show that a `+` stays in range.
error: `transfer` has goals that its tactic doesn't prove
    goal overflow_add-deref_mut, line 44 : (element-value-2.value + args.amount) < (2 ^ 64)
    goal returns-clause-kept, line 45 : ⟦specs.total balances.new ≡ specs.total balances.old⟧ where balances = args.balances
    goal returns-clause-itself, line 45 : ⟦result ≡ true → from ≡ to → balances.new ≡ balances.old⟧ where balances = args.balances, from = args.from, to = args.to, result = true
error: the proof of `ledger` with its tests failed, so nothing is proved
```

**Not covered.** Currencies, a history, saving to disk, threads, what `main` prints.
