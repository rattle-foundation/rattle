# cache

[`src/main.rt`](src/main.rt) is a cache of at most 3 entries. When it is full, `put` forgets the entry that was used longest ago, and `get` counts as a use.

**The contract.** The cache never has more than 3 entries, and no key twice (`sound`). After `put`, the key has the new value (`hit`), and each other key has the value it had before, or none (`honest`): no key ever gets a stale or a foreign value. `get` gives the value that the key has (`hit`) and changes no key's value (`same`). A `get` that finds nothing leaves the list as it was (`missed`). Which entry is forgotten is stated too: after `put`, and after a `get` that finds its key, the list is exactly `stored` (`order`, `used`), which [`specs/Lib.antt`](specs/Lib.antt) defines: the other entries in their order, without the oldest if there is no room, then this one.

**The proof.** `cargo rattle prove` ends in ``Proved `cache` ``. The laws of `stored` are in [`proofs/Lib.antt`](proofs/Lib.antt), with the four short answers that apply them to `put` and `get`. The loops' invariants are in [`proofs/Invariants.antt`](proofs/Invariants.antt).

**A mistake that the tests miss.** Deciding whether there is room before taking the old entry of the key out looks harmless:

```rust
let skip = if cache.len() < SIZE { 0 } else { 1 };
```

All three tests still pass. But putting a new value for a key that a full cache already has now forgets another entry, though there was room. `cargo rattle prove` refuses `renewed`.

**Not covered.** How fast it is: each call walks the whole list and builds a new one, which is fine for 3 entries and not for many. The cache is trusted to come from `put` and `get`, since a caller without a proof can pass any list. What `main` prints.
