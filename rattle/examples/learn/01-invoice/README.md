# 1. A product that cannot overflow

[`src/main.rt`](src/main.rt) totals an order in cents. Run `cargo rattle prove` in this folder.

**What it promises.** For a price up to 1,000,000 and a quantity up to 1,000, `total_cents` never panics and returns exactly `price * quantity`. It does not wrap around.

**Why the proof needs what it needs.** On a `u32`, `*` carries a goal: the product must stay below 2^32. The two `requires` clauses tell the checker how big the numbers are. 1,000,000 times 1,000 is 1,000,000,000, which is below 4,294,967,296. Take away one clause and the goal is open.

**Make it fail.** Raise the limit on `quantity` to 10,000.

<!-- replace: src/main.rt :: quantity ≤ 1_000 } => quantity ≤ 10_000 } -->
```console
$ cargo rattle prove
error: `total_cents` has goals that its tactic doesn't prove
    goal overflow_mul-result, line 8 : (args.price * args.quantity) < (2 ^ 32)
error: the theorem of `invoice` failed, so nothing is proved
```

The goal names the line and the claim. Now the product can reach 2^32 and more.

**Exercise.** Raise the limit on `quantity` as far as the proof allows. Which is the last number that proves?

<!-- solution: solutions/01-invoice -->
<!-- solution-red: src/main.rt :: quantity ≤ 4_294 } => quantity ≤ 4_295 } -->
[Solution](../solutions/01-invoice/src/main.rt)
