# `contracts.py --message-format json`

The contract check (`.github/scripts/contracts.py`) compares the contracts of two revisions as text and names each
function whose promise got weaker. It prints a table for a person. With `--message-format json` (the word that
[`cargo rattle prove`](PROVE-JSON.md) uses) it prints the same findings as data: one JSON object per line on standard
output, for a script or another project's tool. The table is not printed; `--summary FILE` still gets it.
`cargo rattle contracts` prints other lines, the contracts of one package: they have
[their own page](../../rattle/docs/CONTRACTS-JSON.md).

```console
$ python3 -B -I .github/scripts/contracts.py --base v0.1.0-preview.1 --head v0.1.0-preview.2 --message-format json > findings.jsonl
```

Every line has `reason` and `version`. `version` is `1`. A reader skips a line whose `reason` it does not know,
skips a field that it does not know, and refuses a `version` that it does not know.

| `reason` | One line for | When |
|---|---|---|
| `finding` | one row of the table | each one, riskiest first, as the table has them (the table stops at 400 rows, this does not) |
| `contracts-finished` | the end | always the last line, whatever way the check ended |

## A `finding` line

| Field | Holds |
|---|---|
| `id` | The line's number among the `finding` lines of this run, from 0 |
| `rule` | The kind of row as a name that stays the same when a number or a name in the words does not: `mark-added-unconfined`, `requires-added`, `ensures-weakened` |
| `risk` | `"weaker"`, `"unknown"`, `"note"` or `"added"`, the table's column. `weaker` is a promise that got smaller; `unknown` is a change that the check cannot order |
| `needs_reading` | `true` for `weaker` and `unknown`: a person has to read the change, and a pull request has to name it in its `## Contracts` section. `false` for `note` and `added` |
| `kind` | What happened: `"removed"`, `"weakened"`, `"added"` or `"changed"`. `"weakened"` is only a clause that was shortened or got a premise; a clause that is gone is `"removed"` |
| `clause` | The clause as written (`"requires"`, `"ensures"`, `"always"`, `"spec"`, `"canceled"`, `"panics_only_if"`, `"total_if"`, with the `*` that it has), or `null` for a mark, a spec definition, a build setting and the rest |
| `label` | The name that the clause has (`ensures sealed {..}` is `"sealed"`), or `null` |
| `what`, `why` | The row's words as the table has them (`ensures weakened (assumption added)`), and what stands in the brackets (`"assumption added"`) or `null` |
| `subject` | What the row is about: the function's own name, a spec definition, a build target, a file |
| `function` | Who the function is: crate, modules, the type of a method and the name, as `std::process::child::Child::kill`. A method of a trait impl is `http::head::<Head as Drop>::drop`, a function that a trait declares `http::head::Shape::area`. `null` for a row that is about no function |
| `crate`, `module`, `type`, `trait` | The parts of `function`, each `null` where there is none. `module` is `"process::child"`; `type` is the type of an `impl` without its generic arguments; `trait` is the trait of an impl or the trait itself |
| `file`, `line` | Where it is, from the root of the repository. `line` is `null` for a row that has none, such as a file that was too large to read |
| `side` | `"head"`, or `"base"` for something that is gone: `file` and `line` then point into the base |
| `before`, `after` | The text before and after, or `null`. A clause is one conjunct of it (`P → (A × B)` is `P → A` and `P → B`). Each is cut at 4000 characters, and `cut` says whether one was |
| `cited_by` | For a changed spec definition: the contracts that cite it (a list of `path:line` and a word, as the table's last column) |

Every text is printed through the check's own `printable`: control and direction characters are `?`, so that a
function with a hostile name cannot move a cursor or end a line. A line is one line, in ASCII (the rest is `\uXXXX`).

An identity for pairing two reports can be `(rule, function or file, label)`. It is not always unique: two clauses
without a name in one function look the same, so pair by count.

## The last line

`verdict` is `"compared"` (the check ran) or `"failed"` (Git could not compare the revisions: `message` says why, and no
`finding` came before). `exit_status` is the check's own: `0` nothing risky or every risky row named in the pull request
text (`--body-file`, `--body-env`), `1` a risky row that nothing names (the findings are all there), `2` failed.
`base` and `head` are the commits that were compared (40 digits), `findings` and `needs_reading` count the lines above,
`by_risk` counts them by `risk`, and `unnamed` is the number of risky rows that no `## Contracts` section names.
`::error::...`, the line that GitHub reads, goes to standard error in this mode, so that standard output holds only JSON.
A stream with no `contracts-finished` line was cut off.

## What the check does not see

It reads text, as the table does: a changed constant or type that a clause names is no row, and a table without a row does
not say that every promise is the same (see [contracts.md](../../.github/scripts/contracts.md)).

## For rattle-coverage

[rattle-coverage](https://github.com/saromanov/rattle-coverage) reads such findings as a `review` of its own. The fields
map as `risk` to its `kind`, `rule` to `rule`, `what` to `message`, `side` to `side`, `clause` to `clause`, and
`function`, `file`, `line`, `before` and `after` as they are; `needs_reading` and `kind` here have no field there.

## Example

`v0.1.0-preview.1` against `v0.1.0-preview.2`. The check as it was when the second preview was made lists 130 rows (9 `weaker`,
2 `unknown`, 92 `note`, 27 `added`) and the option gives the same 130, each with the same file, line, side, before and
after; the methods among them have their type in `function` now. The check of this version lists 107 rows for the same two
revisions, as the last line below says. Two of the lines, and the last:

```json
{"reason":"finding","version":1,"id":1,"rule":"mark-added-unconfined","risk":"weaker","needs_reading":true,"kind":"added","clause":null,"label":null,"what":"mark added #[unconfined]","why":null,"subject":"kill","function":"std::process::child::Child::kill","crate":"std","module":"process::child","type":"Child","trait":null,"file":"rattle/library/std/src/process/child.rt","line":139,"side":"head","before":null,"after":"#[unconfined]","cited_by":[],"cut":false}
{"reason":"finding","version":1,"id":6,"rule":"requires-added","risk":"weaker","needs_reading":true,"kind":"added","clause":"requires","label":null,"what":"requires added","why":null,"subject":"field_lines","function":"http::head::field_lines","crate":"http","module":"head","type":null,"trait":null,"file":"stack/http/src/head.rt","line":331,"side":"head","before":null,"after":"2 \u2264 at","cited_by":[],"cut":false}
{"reason":"contracts-finished","version":1,"verdict":"compared","exit_status":1,"base":"57318d650629bd6132e010705795f61ebf44e219","head":"af85f4ed9041bf7df397a6970f3e016a6bbbc3bd","findings":107,"needs_reading":12,"unnamed":12,"by_risk":{"weaker":9,"unknown":3,"note":68,"added":27},"message":null}
```
