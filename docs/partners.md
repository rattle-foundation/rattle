# Partner projects

Projects of other people that are built with a published Rattle compiler, so that anyone can see whether the release builds real programs, how long it takes, and whether a build gives the same bytes twice. The list is `tools/partners/projects.json`: the project, its address, a pinned commit, and its Bazel targets. A project is on it only after its author agreed.

Each target is built twice, each time with a new output volume and a new product volume, in a container without network. The table has what the last run found.

<!-- results: python3 tools/partners/check.py --table results.jsonl -->
| project | target | exit | seconds (run 1, 2) | peak memory | size | same bytes twice | compiler offered |
|---|---|---|---|---|---|---|---|
| bob | `//:bob` | 0, 0 | 14, 14 | 0.9 GiB | 1.28 MB | yes | `92172bca5632` |
| bob | `//:bob_proved` | 0, 0 | 261, 274 | 9.1 GiB | 1.87 MB | yes | `92172bca5632` |
| cascabel | `//core:cascabel_core` | 0, 0 | 256, 258 | 9.4 GiB | 83.36 MB | yes (50 files) | `92172bca5632` |
| cascabel | `//examples/hello:hello` | 0, 0 | 367, 284 | 9.0 GiB | 1.41 MB | yes | `92172bca5632` |
| merm | `//crates/merm_core:merm_core` | 0, 0 | 278, 263 | 9.0 GiB | 72.53 MB | yes (50 files) | `92172bca5632` |
| merm | `//:merm` | 0, 0 | 223, 216 | 9.1 GiB | 0.23 MB | yes | `92172bca5632` |
| proven | `//interop/voting:voting` | 0, 0 | 219, 231 | 9.1 GiB | 0.34 MB | yes | `92172bca5632` |
| proven | `//runtime:runtime` | 0, 0 | 220, 227 | 9.0 GiB | 79.75 MB | yes (50 files) | `92172bca5632` |
| rattlesql | `//:rattlesql` | 0, 0 | 258, 248 | 9.0 GiB | 2.89 MB | yes | `92172bca5632` |
| rattlesql | `//bindings:librattlesql.so` | 0, 0 | 7, 8 | 1.1 GiB | 2.84 MB | yes | `92172bca5632` |

The run of this table: preview 4 as it was published (`rattle-x86_64-linux.tar.xz`), all five projects, one run of the script for each, one target at a time with 8 CPUs and 12 GB (14 GB for RattleSQL), on a 64-core machine that did other work beside it. So the seconds are rough.

"Peak memory" is the largest sum of the resident sizes of all processes in the container, sampled every two seconds. "Same bytes twice" says whether every output file of the two builds of a target has the same SHA-256, and "size" is all of them together. The run of this table compared every output file. The compiler is the one of the package, which each build was offered; that a build used it is not shown, because a project's own `.bazelrc` or `MODULE.bazel` can name another. It is named by the first 12 digits of its SHA-256; `results.jsonl` of a run has the full hashes, the exit status of both runs and the size.

## The projects

| project | what it does | how it is checked |
|---|---|---|
| [Bob](https://github.com/Bndrwe/bob) | A 3D modeling, lighting and rendering engine for AI agents | Proved in part: its `BUILD.bazel` says that `//:bob_proved` proves every operator, index and float operation in `src/` safe, and the contracts of its `kernel`. The release binary `//:bob` is built with the proofs skipped |
| [Cascabel](https://github.com/jsl/cascabel) by [Justin Leitgeb](https://github.com/jsl) | A web framework for Rattle | At the project's own compiler pin the [core contracts are proved](https://github.com/jsl/cascabel/blob/9c306294f909b70a8d8f114bd432158e3522557f/core/PROOF-STATUS.md). The notes app has a self-check that the partner build does not run. The server is experimental and has no whole-server proof. |
| [merm](https://github.com/apenugon/merm) by [Akul Penugonda](https://github.com/apenugon) | A Mermaid-to-SVG renderer in one static binary | Proved in part. Its [`PROOFS.md`](https://github.com/apenugon/merm/blob/3ea3c599021d2ae6e32ee9d5109e9f3924774c1e/PROOFS.md) says that the whole program `//:merm` is proved safe (no out-of-bounds access, no integer overflow, no division by zero), and that the contracts of `merm_core` are proved: which bytes an XML escape leaves as they are and that an escaped byte grows to at most 6, that a canvas size is always from 120 to 32768, glyph widths and node boxes, and some bounds and orders of the layout (non-overlap and containment tests, lifelines that only move right). It lists as tested, not proved: the Mermaid grammar, how a layout looks, and the file and standard-stream calls (`#[unconfined]`). The author calls it an early v0.1, and says that Rattle and AnTT have known soundness holes, so that the proofs are no security boundary. |
| [Proven](https://github.com/proven-api/Proven) by [hculap](https://github.com/hculap) | An API framework for coding agents: you declare the API and approve its contracts, the agent writes the handlers in Rattle and proves them | Proved in part. In [the generated voting API](https://github.com/proven-api/Proven/blob/2791921df438ba3052342447daa0cf2194df7da5/interop/voting/README.md) (`//interop/voting:voting`), each handler meets its contract for every valid state and request, and the typed dispatcher selects the right handler. For example, [a vote counts](https://github.com/proven-api/Proven/blob/2791921df438ba3052342447daa0cf2194df7da5/interop/voting/specs/Lib.antt#L292-L312) exactly when the poll exists and the chosen option has fewer than 100 votes. A refusal leaves the state unchanged. In `//runtime:runtime`, [`frame_extent`](https://github.com/proven-api/Proven/blob/2791921df438ba3052342447daa0cf2194df7da5/runtime/src/lib.rt#L13-L30) returns the sum of the header and body lengths if both fit their limits, and nothing otherwise. Separate tests cover HTTP and JSON handling and the rest of the runtime. The partner build does not run those tests. The project is experimental. |
| [RattleSQL](https://github.com/RattleSQL/RattleSQL) by [uburuntu](https://github.com/uburuntu) | Rebuilding SQLite in Rattle. Version 0.2.0 reads a database file and answers a part of `SELECT` | Proved in part. [Its page on the integer decoder](https://github.com/RattleSQL/RattleSQL/blob/2c27d0640f06ca8937925f50f99595c6225a143ca5129c25423ee640039a895f/docs/varint.md) says what is proved: SQLite's one to nine byte integers are read with the right value and the right length, for every input. It says that SQL, what the caller makes of those integers and system I/O are outside this proof. `//bindings:librattlesql.so` is the library for the C, Python and Node.js drivers; the crate that joins it to the engine is [built without proofs](https://github.com/RattleSQL/RattleSQL/blob/2c27d0640f06ca8937925f50f99595c6225a143ca5129c25423ee640039a895f/bindings/BUILD.bazel). The project compares its results with SQLite on real files; the partner build does not run those tests. |

The listings of [Cascabel](https://github.com/rattle-foundation/rattle/issues/327) and [merm](https://github.com/rattle-foundation/rattle/issues/364) use the `module` layout, which overrides the project's Rattle module with the release checkout during fetch, build and product lookup. merm's `MODULE.bazel` and `BUILD.bazel` files were read at the pinned commit before the first fetch: they take modules from the central registry and a Rust toolchain by hash, and define no repository rule of their own.

[Proven](https://github.com/rattle-foundation/rattle/issues/532) uses the `module` layout and [pins an older Rattle](https://github.com/proven-api/Proven/blob/2791921df438ba3052342447daa0cf2194df7da5/toolchain/pins.env). [With preview 3](https://github.com/rattle-foundation/rattle/issues/532#issuecomment-8071200924), voting at `eeae904029` and runtime at `15221728cb` each built twice with the same bytes. [With preview 4](https://github.com/rattle-foundation/rattle/issues/532#issuecomment-8126812962), voting at `2791921d` built and proved. Both builds produced the same bytes. [The move from `15221728cb` to `2791921d`](https://github.com/proven-api/Proven/compare/15221728cbb5aa00c300eca778729f62c7eac98f...2791921df438ba3052342447daa0cf2194df7da5) leaves `runtime/` and `MODULE.bazel` unchanged. At the new pin, `MODULE.bazel` names only the Rattle dependency. Neither it nor the targets' `BUILD.bazel` files define a repository rule.

[RattleSQL](https://github.com/RattleSQL/RattleSQL/issues/2) uses the `module` layout. Its repository names commits by SHA-256, so its pin has 64 digits. Its build files were read at that commit before the first fetch: they use only Rattle's rules and `rules_cc`, and define no repository rule of their own.

"Proved" means that AnTT checks a stated property, and only that property; "tested" means that tests run it; "experiment" means that its author does not offer it for use yet. The words about a project are about the pinned commit.

The [README](../README.md#working-with) also names projects that we work with and that this check does not build. Elsewhere, [rattlebell](https://rattlebell.com) is an independent registry of Rattle packages, not run by this project.

## Ask to be listed

[Open an issue](https://github.com/rattle-foundation/rattle/issues/new/choose) as the author of the project, or with its author's yes written in the issue. Give its name, its address, what it does, whether it is proved, tested or an experiment, the commit to pin and the Bazel targets to build.

A listing is no review and no recommendation. Nobody here has audited a listed project, and a build that passes says that it builds, not that it is correct or safe. The author can ask to be taken off at any time.

## We use this in earnest

Nobody is listed here yet. The [README](../README.md#status) advises against production use today.

## Repeat it

You need Docker, Python 3.9 or newer, and the package of a release (`rattle-x86_64-linux`, as a `.tar.xz` or a `.tar.gz`):

    python3 tools/partners/check.py --package rattle-x86_64-linux.tar.xz --out results.jsonl
    python3 tools/partners/check.py --table results.jsonl

The script reads the package as a stream and refuses a name outside its folder and a link that is absolute, uses `..` or leaves the folder. It fetches this repository at the commit that the package was built from, and each project at its pinned commit. Then, for each target, twice: `bazel fetch` with network, and `bazel build` without. `--only NAME` runs one project (an unknown name is refused); `--docker "docker -H ssh://host"` uses Docker on another machine (a command that starts with `ssh` is refused: ssh would run half of a script outside the container); `--cpus` and `--memory` set the limits (a proof of a large project wants 12 GB).

What this trusts, and what it does not. Nothing of a project runs on your machine: everything runs in containers, as an ordinary user, with no capabilities. The git fetch runs no code of the project. **`bazel fetch` does run code of the project**: it evaluates the project's `MODULE.bazel` and repository rules, which can start any program, and it has network. It sees only the volumes of that one run of that one project (sources, repository cache, output folder), holds no credential, and can write neither this repository's checkout nor the Bazel binary, which are mounted read-only. A project's own `tools/bazel` wrapper is never run (`BAZELISK_SKIP_WRAPPER=1`). The builds have no network at all, and each of the two runs of a target gets new volumes for the sources, the repository cache, the output and the product, with a new checkout and a new `bazel fetch` (so the project is downloaded twice per target); the only volumes that both builds see are the checkout of this repository and the Bazel binary, and both are read-only in a build. So the second build has nothing of the first to read. The hashes of the products and of Bazel are taken afterwards in a container that runs none of the project's code. Seconds and peak memory are read inside the build container, so a project's own code could misstate them. Treat a project you do not know as untrusted, and run the script on a machine that you can throw away.
