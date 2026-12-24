# 7. A parser that never panics

[`src/main.rt`](src/main.rt) reads the length field of a packet: a version byte, a length in two bytes, and then that many bytes.

**What it promises.** For any bytes at all, `payload_length` does not panic. If it says `Some n`, the packet has the 3 header bytes and `n` more, and `n` is what the two length bytes say. A packet with fewer than 3 bytes gives `None`. It does not promise a `Some` for each good packet.

**Why the proof needs what it needs.** Each `packet[1]` carries a goal: the index is in range. The first `if` proves it. The clause `fits` is the check that parsers forget. A length field comes from outside and may lie, so the second `if` compares it with the bytes that are there.

**Make it fail.** Forget the three header bytes in that check.

<!-- replace: src/main.rt :: if 3 + length > packet.len() => if length > packet.len() -->
```console
$ cargo rattle prove
error: `payload_length` has goals that its tactic doesn't prove
    goal returns-clause-fits, line 21 : ⟦(n : ℕ) → result ≡ Some n → 3 + n ≤ length packet.now⟧ where packet = args.packet, result = option-Option-make-Some ℕ length.result
```

**Exercise.** Refuse a packet whose version byte is not 1. Promise it.

<!-- solution: solutions/07-packet -->
[Solution](../solutions/07-packet/src/main.rt)
