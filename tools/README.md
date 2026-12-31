# tools

Scripts for working on this repository: checks to run before a pull request, git hooks, and a script that merges changes from another tree.

| File | What it does |
|---|---|
| [`check.py`](check.py) | Runs on your machine the repository checks that CI runs: links, names, notes, the scripts' own tests. Start here: `python3 tools/check.py`. It needs Python 3.9 or newer, and it says which steps it could not run. |
| [`hooks/`](hooks) | Optional git hooks. `bash tools/hooks/install.sh` copies them into your clone's `.git/hooks`. Do not point `core.hooksPath` at the folder: Git would then run the hooks of whatever branch you check out. A hook says what it did not run. The pre-push hook runs the planted bugs of the CI tools only with `RATTLE_HOOKS_TRUST=1`, because they run code of the tree: set it when you have read the change. CI runs them for every pull request that changes a workflow or `tools/ci/`. |
| [`no-core-in-checkout.sh`](no-core-in-checkout.sh) | Fails if a large core dump lies in the checkout. The pre-commit hook calls it. |
| [`bench/`](bench) | Measures builds and programs with `perf stat -e instructions:u` (one file per commit) and compares two commits against a limit. |
| [`bisect/`](bisect) | Finds the optimizer's pass, and the function, that broke a program built with `-O3`. |
| [`fuzz/`](fuzz) | Writes random programs, builds them with rustc and with Rattle, and reports where the two differ. |
| [`contracts/`](contracts) | Lists what the contract of each public library function says of what the function gives back, and fails for a new one that says nothing. [`LIBRARY.md`](contracts/LIBRARY.md) has a line for each module. |
| [`packages/`](packages) | Fetches the newest version of every package of a public index slowly and once, checks, builds and proves each in a container with no network, and compares two runs. `nightly-packages.yml` runs it weekly on GitHub's free runners. |
| [`library/`](library) | Compares the stable items of Rust's `core`, `alloc` and `std` with ours, and writes a table of what is missing. Also runs the tests of Rust's library with ours. |
| [`tasks/`](tasks) | The bot behind `/claim` and `/split` on issues, and two scripts for you: `free.py` lists the free tasks, `who.py PATH` says who is working on a path. See [`docs/tasks.md`](../docs/tasks.md). |
| [`sync/`](sync) | Merges the main branch of a related project into this one, after moving its files to our layout. Maintainers use it; see [`docs/project/SYNC.md`](../docs/project/SYNC.md). |

The checks themselves live in [`.github/scripts`](../.github/scripts). The tools of each part have their own folder: [`antt/tools`](../antt/tools) and [`rattle/tools`](../rattle/tools).

## Get the compiler for a checkout

On x86-64 Linux, from the root of a checkout you trust, with Git and the [GitHub CLI](https://cli.github.com/)
signed in to github.com:

```sh
python3 tools/ci/compiler.py fetch-main
rattle/build/rattle --version
```

This gets just the compiler, not a proof kit or cached verdicts. The command compares the **committed** inputs at
`HEAD` with those of successful `compiler.yml` pushes to `rattle-foundation/rattle`'s `main`. It verifies the
executable against the SHA-256 from the same run before installing it. A commit that only changes docs can
share a compiler, so the commit printed by `--version` can differ. A matching local binary is checked again,
not downloaded. A different file is never replaced: move it aside or pass `--out FILE`.

The binary is kept for one day, the checksums for 90. If your commit has no matching download, the command
stops. Use `--rev main` to request the compiler for a local base branch explicitly, or
[build from source](../rattle/README.md#building-from-source). A compiler for the base can check your library
edits; it does **not** include any changes you made to the compiler. This is for local work, not a release build.

## Which tests and proofs does my edit reach?

From a full checkout you trust, with the [Bazel setup for Rattle](../rattle/README.md#building-from-source):

```sh
python3 tools/ci/bazel_select.py local                  # edits since HEAD, including new files
python3 tools/ci/bazel_select.py local --base main      # also include commits since that base
python3 tools/ci/bazel_select.py local --base main --run
```

The first two commands query Bazel without building. The last queries again and runs the list against the files on disk.
It needs `rattle/build/rattle`. The comparison is with the exact commit you name. It includes staged and unstaged changes
and untracked files that Git does not ignore. Save your edits first. As with any Bazel run, don't change the checkout
underneath it.

Selection follows packages, not individual functions. It includes the tests, manual compiler proofs and stack builds
that CI selects, and builds affected library proof crates even if no test uses them. A change to `core` can reach most
of the tree. There is no CI shard limit or automatic `bazel clean`. A partial query stops the run. A listing or an
empty selection isn't a proof. This uses your local compiler and Bazel cache, not a freshly bootstrapped compiler.

`--run` leaves jobs, CPU, memory, test retries and proof step caches to your Bazel settings. When disk is tight,
put `build --define=step_caches=drop` in `rattle/user.bazelrc`. That works in `rattle`, `stack/http` and
`stack/crypto`; only `rattle` defines the `small-disk` shorthand. Leave the setting out for
[rechecking the compiler](../rattle/bootstrap/recheck/README.md).

The command still sets `checked=off` so it doesn't take prechecked outputs, and `--keep_going` so a failed
target doesn't hide other independent failures. It checks versioned module locks and leaves ignored ones alone.
