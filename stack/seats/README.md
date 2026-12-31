# seats

A small web app with a database: book seats of a house that has 20. It is one file, [`src/main.rt`](src/main.rt), with one rule under a contract:

```rust
#[total]
fn book(taken: u32, want: u32) -> Option<u32>
    ensures fits { (now : _) → result ≡ Some now → now ≤ 20 × now ≡ taken + want }
```

When `book` says yes, the new count is `taken + want` and is at most 20, for every pair of numbers.

## Run it

With `cargo rattle` installed, in the source:

```sh
cd stack/seats
cargo rattle build --release
./target/release/seats   # then open http://127.0.0.1:8080/ in a browser
```

The bookings are kept in `seats.db` in that folder. Stop it with Ctrl+C.

## Prove it, then break it

On x86_64 Linux:

```sh
cargo rattle prove
```

It ends with `Proved ... seats`. It took about a minute and a half with 4 cores and nothing kept from an earlier run, and 3.8 GB of memory (measured in a container, page cache included).

Now change one line of `book` in `src/main.rt` and let a booking ignore the seats that are taken. Replace

```text
want <= SEATS - taken
```

with

```text
want <= SEATS
```

and run `cargo rattle prove` again. It refuses:

```text
summary: src/main.rt:23: `book`: the proof did not show that an `ensures` holds.
...
    values at this goal: in `book` (src/main.rt:23), the `ensures fits` does not follow. taken = 20, want = 1, now = 21, then result = Some(21), usize::BITS = 32 fit everything that is known here. Either the code is wrong there, or an invariant or a `requires` is missing.
```

With all 20 seats taken, one more would be booked. (`usize::BITS = 32` is part of the message and plays no role here.)

## What is not proved

The contract is `book`'s, and nothing more. These are tested and not proved:

- the number of taken seats, which the app adds up from the database and gives to `book`;
- the lock that is held from that reading to the writing, so that two requests can't both get the last seat;
- the HTML, the routes and the reading of the form.

For the rest of the app, and for the libraries that it uses, `prove` shows that there is no undefined behavior, under the assumptions in [the threat model](../../rattle/docs/THREAT_MODEL.md); it says which contracts it did not check.

## Tests

`cargo rattle test` in this folder calls `book` at its edges, goes through the routes with a real database file, and lets two requests race for the last seat 1,000 times.
