# report

A command-line tool: the total of an amount column of a CSV file, for each value of another column.

```console
$ cat sales.csv
region,amount,note
north,12.5,"a, b"
south,3,x
north,0.07,"two
lines"
$ cargo rattle run --release -- --by region --sum amount sales.csv
region,amount
north,12.57
south,3.00
```

It uses [`args`](../../../stack/args/README.md) and [`csv`](../../../stack/csv/README.md).

| File | What it holds |
|---|---|
| `src/main.rs` | The command line, the file, the messages. Plain Rust: tested, not proved |
| `src/lib.rt` | `tally`, the sum for each group, with its contract |
| `proofs/` | The loop's invariant, and the line that asks for the library's lemmas on sums |

## What is proved

When `tally` gives totals, there are `count` of them and together they are the sum of all amounts (`sum` and its lemmas are the library's, in `Rattle.alloc.specs.Lemmas.Totals`): no amount is lost, counted twice or wrapped past `u64::MAX`. The contract does not say that each amount went to its own group, and nothing is proved of reading the file or an amount; `cargo rattle test` tries those.

```sh
cargo rattle test
cargo rattle prove   # x86_64 Linux
```
