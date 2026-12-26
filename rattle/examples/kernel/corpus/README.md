# Reference verdicts

What the two Rust kernels say of each fixture, of each file of `tests/`, and of each mutant of those that they accept. The kernel in this folder is compared
with these tables, and never reads them.

| Table | Made by | Columns |
|---|---|---|
| `reference.tsv` | `python3 tools/reference.py` | file (below `antt/`, or `tests/…` for this folder's own), sha256, the fixture's header, `antt check`, `antt-core --kernel new`, `antt-core --kernel proved`, seconds of each |
| `mutants.tsv` | `python3 tools/mutate.py` | the fixture, the kind of edit, its number, the first 16 digits of the text's sha256, the three verdicts |

Both keep the rows whose hash is known, so a second run asks only about new text. The mutants themselves are made again from
the seed in `tools/mutate.py`. Scratch files go to `/dev/shm`: on the busy disk of the machine where this was made, making a
file took longer than checking it.

## The commands, and what they print

    ANTT_CACHE_DIR=$(mktemp -d) antt check --no-cache FILE.core.antt
    antt-core --kernel new FILE.core.antt
    antt-core --kernel proved FILE.core.antt

| | `antt check` | `antt-core` |
|---|---|---|
| Accepted | status 0, `FILE: ok, 11 definition(s), 2 data declaration(s), …` | status 0, last line `passed` |
| Refused | status 1, `FILE:40:16: TypeMismatch: in the body of …`, last line `rejected [TypeMismatch]` | status 1, `antt-core: "FILE": claim: 39:1: TypeMismatch: …` |

- **Every fixture is a whole file.** None needs a module before it.
- **Axioms.** Both programs refuse a file that declares an axiom unless `--allow-axioms NAME,…` names it. The harness passes
  the names of the file's own `axiom` lines, since the fixtures under `axioms/` state the verdict of the kernel, which admits them.
- **Item.** `antt check` names the kind in its last line, so the harness takes the refused item from `antt-core`.

## Where the verdicts differ

- `core/OwnConstructorNamedPrimTwin` and `core/UsersNameUnderPrimTwin` are accepted by `antt check`, and `antt-core` refuses them under either
  kernel: "no input may declare a name under Prim". `antt/docs/core-checker.md` states that rule of its inputs, so no kernel disagrees with another.
- On 18 reject fixtures the two kernels name another kind for the same refusal, as `antt/docs/kernel/proved.md` says they may.
- On four reject fixtures `antt-core` names an item and the header names none, so there the kind alone is compared.
- The mutants on which the three disagree are all of those two files, for the same reason.
- `kernels/judge/tests/natives.core.antt` and `long_runs.core.antt` are inputs of the judge's own test program, whose lines `native N` no
  other reader takes. `antt` and `antt-core` answer `Parse`.
