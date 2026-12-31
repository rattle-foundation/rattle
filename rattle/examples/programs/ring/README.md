# ring

A queue of up to eight values in a fixed array. `push` adds at the back, `pop` takes the oldest, and both positions wrap round the end.

**The contract** speaks of the queue, not of the array. `contents` in [`specs/Lib.antt`](specs/Lib.antt) lists what the buffer holds, oldest first. `new` is an empty list. `push` says `true` whenever there is room, and then the value is at the end of the list; if the buffer is full it says `false` and changes nothing. `pop` takes the first value of the list; on an empty queue it says `None` and changes nothing. The `ghost` field `fits` of the struct says what always holds: `head < 8` and `len ≤ 8`.

**The proof** needs no invariant and no lemma of its own, only two more rule sets. `contents` reads the array with `get_or`, and the laws of `get_or` after a write are in `elements`, which [`proofs/Lib.antt`](proofs/Lib.antt) adds to `with_reads`, which is `auto` with the laws of reads.

**A mistake that it refuses.** In `push`, write `self.len % 8` where it says `(self.head + self.len) % 8`. That is right until the first `pop`, and both tests pass:

```console
$ cargo rattle prove
...
open: 1 goal not proved (each is above, with the facts that it may use):
  src/main.rt:46  impl-Ring-push-returns-clause-added : ⟦result ≡ true → specs.contents self.new.0 self.new.1 self.new.2 ≡ specs.contents self.old.0 self.old.1 self.old.2 ++ [ x ]⟧ where self = args.self...
...
```

**Not covered.** The program in `main`, which prints: it is `#[unconfined]`.
