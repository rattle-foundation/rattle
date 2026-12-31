# Programs that must keep building

Version 0.1.0 promises that a program that builds with it builds with every 0.1.x, unless a fix for a false proof, a miscompilation or a security fault has to refuse it. This folder is the check of that promise: a set of small programs of our own, what each of them did with a released package, and a script that runs them again with a newer one.

It is what Rust's `crater` does for the compiler, on a fixed set of our own programs.

## Run it

The script needs an unpacked Linux package (`rattle`, `std/`, `prove/`, `antt`, `cargo-rattle`), Python 3.11 or later, and no network.

```console
$ python3 compatibility.py --package ~/rattle-x86_64-linux --sources CHECKOUT
ok   contracts                        proved    12.9s
...
109 programs, 0 changed, 1700 s of work
```

`CHECKOUT` is a checkout of the **tag of the release that the records were made with**, not of `main`: the promise is about the programs as their users had them. The script copies each program into a fresh folder, then:

| Step | What is compared |
|---|---|
| `cargo rattle build` | whether it builds, and the refusal's first line if not |
| the program | its output and exit status |
| `cargo rattle test` | each test's line and the summary |
| `cargo rattle prove` | `proved` or not, the items that were proved, axioms |
| `antt print` of the crates' contracts | what each `requires`, `ensures`, `total_if`, `panics_only_if`, `canceled` and invariant means, as the checker holds it |
| the proved program | its output again |
| each wrong variant | that it builds and is **not** proved |

Any difference fails, and so does a program with no record, a record with no program, and a program whose text changed since it was recorded. A program that was proved and now only builds is reported as `NO LONGER PROVED`. Times are printed, not compared.

A difference is not always a broken promise. A patch release may change how the standard library states a contract, and then the printed statements differ although no program means less. Read each one. If it is allowed (a fault fix, named in the release notes, or a change of form only), record it again and say in the pull request why.

`controls.py` plants faults (a refused program, a lost proof, a dropped clause, a false claim that is proved, another program from the same source) and requires that the script reports each:

```console
$ python3 controls.py --package ~/rattle-x86_64-linux --sources CHECKOUT
```

`test_compatibility.py` needs no compiler: it checks that `programs.json`, the programs and the records agree.

## Records

`expected/NAME.json` is what happened and `expected/NAME.statements` is what the clauses meant. Write them with `--record`, with the package of the release that makes the promise, and read the diff. The records that are here were made with a candidate of `0.1.0-preview.4` over the programs of the tag `v0.1.0-preview.3`, so `CHECKOUT` is that tag for now. They are to be made again with `0.1.0`.

## Add a program

1. A new program goes to `programs/NAME/` as a `cargo rattle` package (`Rattle.json`, `src/`, `specs/`, `proofs/`). Write it yourself; no code from elsewhere, except a program whose author gave it for this folder (below). A program that is in the repository already is named by its folder (`from`), not copied.
2. Add its line to `programs.json`:

   | Key | Meaning |
   |---|---|
   | `name`, `features` | the record's name, and which documented features it is here for |
   | `own` or `from` | its folder, below this one or below the repository |
   | `crate` | the crate that is the program |
   | `with`, `crate_deps`, `deps` | for a `from` program with no `Rattle.json`: the other crates' folders and what each crate needs |
   | `args`, `stdin` | what it is run with |
   | `test` | also run `cargo rattle test` |
   | `reject` | wrong variants: `file`, `old`, `new`; `old` is there exactly once |
   | `no_prove` | only build and run, for code that is not proved |
   | `omit` | files of a needed crate to leave out |

3. `--record --only NAME`, read the two files, and commit them with the program.

Give a program that has contracts a wrong variant: it is what notices a checker that accepts too much.

## Programs from other people

Their files are as their authors wrote them, headers too. `programs.json` names the author and the source.

| Program | Author | Source | License |
|---|---|---|---|
| `bech32` | apenugon | [rattle-seeds, commit 9240201](https://github.com/apenugon/rattle-seeds/tree/9240201df5e888c799e802b0e024404490829e58/bech32), given in issue #794 | Apache-2.0 (`programs/bech32/LICENSE`) |
| `asn1_der_strict_codec` | apenugon | [rattle-seeds, commit d5fcf61](https://github.com/apenugon/rattle-seeds/tree/d5fcf615803c0089fe071fe048bb282bb9509669/asn1_der_strict_codec), given in issue #794 | Apache-2.0 (`programs/asn1_der_strict_codec/LICENSE`) |
| `aho_corasick` | apenugon | [rattle-seeds, commit d5fcf61](https://github.com/apenugon/rattle-seeds/tree/d5fcf615803c0089fe071fe048bb282bb9509669/aho_corasick), given in issue #794 | Apache-2.0 (`programs/aho_corasick/LICENSE`) |
| `stock` | oxura | [a comment in issue #794](https://github.com/rattle-foundation/rattle/issues/794#issuecomment-8128527868) | Apache-2.0 |
| `escrow` | drosi94 | [stellarfirm-rattle-lab, commit 6a20710](https://github.com/astrocodelp/stellarfirm-rattle-lab/tree/6a20710298cba9433e71b44b459b23b3fce7ec19/programs/escrow), given in issue #794 | Apache-2.0 (`programs/escrow/LICENSE`) |

## Not covered

The Bazel rules (`rattle_binary`, `rattle_library`), Windows, `--release`, packages fetched from a `url` with a `sha256`, cargo features, `const_eval`, `asm` other than one program, and the libraries of `stack/` other than what the web service uses (`http`'s parser and router, `json`, `db`). `stack/server` is not among them, since preview 3 does not compile it. The web service is built and run, not proved. Statements of the standard library's own contracts are covered only as far as a program's proof rests on them.

## What the programs cover

| Feature | Programs | For instance |
|---|---:|---|
| requires | 42 | `closures`, `contracts`, `dependencies` |
| ensures, named | 17 | `contracts`, `example-zlib-cli`, `learn-03-newline` |
| #[total] | 35 | `by-hand`, `closures`, `contracts` |
| #![total] | 10 | `program-assembly`, `program-assuming-numbers`, `program-by-hand-slots` |
| #[never_panics] | 9 | `example-chunks`, `example-zlib-cli`, `program-cat` |
| #[unconfined] | 24 | `by-hand`, `closures`, `contracts` |
| total_if | 7 | `program-by-hand-clauses`, `program-cancel`, `program-counter` |
| panics_only_if | 8 | `example-chunks`, `program-by-hand-clauses`, `program-cancel` |
| canceled | 2 | `program-by-hand-clauses`, `program-cancel` |
| io clauses | 9 | `example-zlib-cli`, `program-by-hand-clauses`, `program-cat` |
| requires* / ensures* (raw memory) | 1 | `program-by-hand-clauses` |
| spec { } limits | 3 | `program-allowing-frugal`, `program-by-hand-clauses`, `program-endless` |
| ghost parameter in a signature | 8 | `learn-04-span`, `model`, `program-by-hand-clauses` |
| ghost block imports | 9 | `example-zlib-cli`, `learn-02-lookup`, `learn-03-newline` |
| ghost field (type invariant) | 4 | `learn-04-span`, `model`, `program-by-hand-slots` |
| impl Model | 6 | `learn-04-span`, `model`, `program-assembly` |
| ghost member of a trait | 2 | `program-keyed-channel`, `trait-ghost` |
| std::slot | 1 | `program-by-hand-slots` |
| Seen snapshot | 1 | `snapshot` |
| prove! | 3 | `lemma`, `program-macros`, `snapshot` |
| specs/ definitions | 35 | `by-hand`, `contracts`, `example-chunks` |
| loop invariant | 17 | `example-zlib-cli`, `learn-03-newline`, `learn-06-door` |
| loop measure | 7 | `learn-03-newline`, `learn-08-point`, `loops` |
| recursion size | 3 | `program-forks`, `program-separate-c`, `recursion` |
| hand proof of a goal | 29 | `by-hand`, `example-chunks`, `example-zlib-cli` |
| rule set / default tactic | 44 | `closures`, `contracts`, `dependencies` |
| wrapping/checked/saturating | 10 | `closures`, `first-dungeon-crawl`, `floats` |
| floats / MaybeNan | 12 | `first-fraction-arithmetic`, `first-grades`, `first-grocery-receipt` |
| casts | 7 | `first-bank`, `first-grades`, `first-grocery-receipt` |
| linear types / Drop derive | 13 | `learn-04-span`, `model`, `program-cancel` |
| destructor | 2 | `program-linear`, `program-owner-app` |
| generics with bounds | 16 | `async`, `async-closure`, `first-matrix-product` |
| dyn | 10 | `first-bank`, `first-lunar-lander`, `first-shape-report` |
| impl Trait | 43 | `async`, `closures`, `first-bank` |
| associated types | 13 | `async`, `first-fraction-arithmetic`, `first-maze` |
| closures with clauses | 2 | `closures`, `program-by-hand-clauses` |
| async fn / await | 7 | `async`, `async-closure`, `program-blocks` |
| pin | 6 | `async`, `async-closure`, `program-blocks` |
| Simd | 1 | `simd` |
| asm fn | 1 | `program-assembly` |
| raw pointers | 3 | `program-by-hand-clauses`, `program-cells`, `program-counter` |
| unsafe | 9 | `program-assuming-numbers`, `program-by-hand-clauses`, `program-by-hand-scan` |
| foreign functions | 1 | `program-assuming-numbers` |
| threads | 12 | `example-chunks`, `program-cells`, `program-counter` |
| Mutex | 6 | `program-cells`, `program-counter`, `program-forks` |
| atomics | 7 | `example-chunks`, `program-by-hand-scan`, `program-counter` |
| channels | 2 | `program-keyed-channel`, `threads` |
| Rc / Arc | 5 | `language`, `program-cells`, `program-keyed-channel` |
| Cell / RefCell | 5 | `language`, `program-cells`, `program-dekker` |
| collections | 5 | `collections`, `first-maze`, `first-maze-solver` |
| String / formatting | 35 | `cli-tool`, `example-zlib-cli`, `files` |
| macro_rules | 3 | `language`, `program-linux-tcp`, `program-macros` |
| const / static | 18 | `example-zlib-cli`, `first-game-of-life`, `first-grades` |
| thread_local | 1 | `program-destructors-layers-app` |
| process args / env | 3 | `cli-tool`, `program-cp`, `program-inputs-echo` |
| files | 6 | `files`, `program-cp`, `program-head` |
| sockets | 2 | `program-linux-tcp`, `web-service` |
| Rust dialect | 44 | `async`, `async-closure`, `cli-tool` |
| #[test] | 2 | `program-by-hand-scan`, `tests` |
| async closure | 1 | `async-closure` |
| target attribute | 1 | `targets` |
| packages: a dependency by path | 1 | `dependencies` |
| several crates in one program | 13 | `two-crates`, `program-queue-app` |
| web service, JSON, database | 1 | `web-service` |

A feature is counted where its text appears in a program's source. Without a program: cargo features and `cfg`, `const_eval` and `size_of`, packages from a `url`.
