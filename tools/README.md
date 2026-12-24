# tools

Scripts for working on this repository: checks to run before a pull request, git hooks, and a script that merges changes from another tree.

| File | What it does |
|---|---|
| [`check.py`](check.py) | Runs on your machine the repository checks that CI runs: links, names, notes, the scripts' own tests. Start here: `python3 tools/check.py`. It needs Python 3.9 or newer, and it says which steps it could not run. |
| [`hooks/`](hooks) | Optional git hooks. `bash tools/hooks/install.sh` copies them into your clone's `.git/hooks`. Do not point `core.hooksPath` at the folder: Git would then run the hooks of whatever branch you check out. |
| [`no-core-in-checkout.sh`](no-core-in-checkout.sh) | Fails if a large core dump lies in the checkout. The pre-commit hook calls it. |
| [`bench/`](bench) | Measures builds and programs with `perf stat -e instructions:u` (one file per commit) and compares two commits against a limit. |
| [`fuzz/`](fuzz) | Writes random programs, builds them with rustc and with Rattle, and reports where the two differ. |
| [`tasks/`](tasks) | The bot behind `/claim` and `/split` on issues, and two scripts for you: `free.py` lists the free tasks, `who.py PATH` says who is working on a path. See [`docs/tasks.md`](../docs/tasks.md). |
| [`sync/`](sync) | Merges the main branch of a related project into this one, after moving its files to our layout. Maintainers use it; see [`docs/project/SYNC.md`](../docs/project/SYNC.md). |

The checks themselves live in [`.github/scripts`](../.github/scripts). The tools of each part have their own folder: [`antt/tools`](../antt/tools) and [`rattle/tools`](../rattle/tools).
