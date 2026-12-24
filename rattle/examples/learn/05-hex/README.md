# 5. Two functions that undo each other

[`src/main.rt`](src/main.rt) writes a byte as two hex digits and reads them back.

**What it promises.** `round_trip` returns its argument, for each of the 256 bytes. `to_hex` and `from_hex` each promise one exact thing, written in [`specs/Lib.antt`](specs/Lib.antt) as `hex_char` and `hex_value`. Nothing says that they fit together. The proof of `round_trip` shows it.

**Why the proof needs what it needs.** `round_trip` has a branch `_ => 0` that must never happen. The checker has to show that `from_hex` of what `to_hex` wrote is always `Some`. The two specs are `abbrev pub`, so the tactic can open them and do the arithmetic. Specs that it could not open would leave this goal open.

**Make it fail.** Put the digits back in the wrong order.

<!-- replace: src/main.rt :: h * 16 + l => l * 16 + h -->
```console
$ cargo rattle prove
error: `round_trip` has goals that its tactic doesn't prove
    goal returns, line 38 : ⟦result ≡ byte⟧ where byte = args.byte, result = after-match.value
      -- at `known.args.byte` = `18`…
```

The byte 18 is 0x12. Swapped, it comes back as 0x21, which is 33.

**Exercise.** Let `from_hex` read the capital letters `A` to `F` as well. Change the spec too.

<!-- solution: solutions/05-hex -->
[Solution](../solutions/05-hex/src/main.rt)
