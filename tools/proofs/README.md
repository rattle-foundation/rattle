# tools/proofs: run the proofs that a change reaches

The compiler's own proofs and the proofs of `stack/` are Bazel targets that GitHub's free runners are too small to run (a full run
needs 12 CPUs, 28 GB of memory and more than 40 GB of disk). This folder works out which of them a change can reach, runs those
in a container on a machine of ours, and says plainly what it ran, what it left out, and whether `main` fails the same.

    python3 tools/proofs/run.py BASE HEAD            what the change reaches, then run it (limits below)
    python3 tools/proofs/run.py BASE HEAD --plan     only the workspaces and packages reached; git only, seconds
    python3 tools/proofs/run.py BASE HEAD --query    also ask Bazel for the exact targets (one short container), build nothing
    python3 tools/proofs/run.py --all HEAD --main    every proof of the tree of main, 120 GB allowed (night work)
    python3 tools/proofs/run.py HEAD --prime         the one step WITH network, for a tree maintainers have read (below)
    python3 -m unittest discover -s tools/proofs     the tests of this folder (stdlib only, no container)

BASE and HEAD are any commits git knows. Options: `--cpus 12 --mem 28 --hours 4 --disk 40` (the limits; the machine kills the run
at the time or disk limit), `--name`, `--compiler NAME` (a built compiler of the cache volume instead of the pinned one; the
result names it), `--keep` (keep the run's volume). Exit code: 0 pass or nothing to run, 1 FAIL, 2 INCOMPLETE or ERROR.

## Where to call it from

Stage 2 of `docs/ci.md`, and only for events that cannot be started by a stranger: the merge queue (`merge_group`) and the push to
`main`. For a pull request, call it by hand or from a job that waits for an approval (a GitHub environment with a required
reviewer); `workflow_rules.py` forbids a self-hosted runner in a workflow that a pull request starts, and this tool must keep to
that. The call is one line: `python3 tools/proofs/run.py "$BASE" "$HEAD" | tee -a "$GITHUB_STEP_SUMMARY"`, with both commits
fetched (`fetch-depth: 0` or the two shas) and `persist-credentials: false`. The tool reads git objects only; it needs no token.
`tools/ci/plan.py` may call `python3 tools/proofs/run.py BASE HEAD --plan` to learn whether the change reaches a proof at all
(it prints which workspaces and packages; nothing is built); the real job is only started when it does.

## What it does

1. **Reach** (`reach.py`, no Bazel): the changed paths go to a workspace (`rattle/`, `stack/http`, `stack/crypto`: every folder
   with a `MODULE.bazel`) and to the nearest Bazel package. A stack workspace uses `@rattle`, so a change under `rattle/` reaches it
   too. `antt/`, `x86-model/`, `rattle/bazel/`, `*.bzl`, `rattle/third_party/`, `rattle/bootstrap*` and the module and `.bazelrc`
   files select everything of the workspace(s) they feed. A path that is no input of any proof (docs, `tools/`, `.github/`, a
   `stack/` crate without a workspace) is listed as LEFT OUT with the reason. A path inside a workspace but in no package
   is left out loudly, never silently.
2. **Targets** (`driver.py`, in the container): per workspace one `bazel query`: `tests(rdeps(//..., set(<packages>)))` for
   `rattle/` (the non-manual tests of `//...` and the members of `//compiler:proved`, which are the compiler's own proofs),
   `kind('rule', rdeps(...))` for a stack workspace (a `rattle_library` proves its contracts when it is built). `//compiler:verdicts`
   is a filegroup, so it is built, not tested, when the compiler changed or everything is selected. A package that does not load
   (a broken `BUILD.bazel`) is reported as a failure `load:PACKAGE` with Bazel's message, and the rest is still queried.
3. **Run**: `bazel test --keep_going --flaky_test_attempts=2 --define checked=off` per workspace, then, when `antt/`, `logic/` or
   `reference/` changed, `antt check logic/...` and `antt check reference`. All with a read-only repository cache and no network.
4. **Result** (`bep.py`, `verdict.py`): from Bazel's build events and logs, per target `pass`, `flaky`, `fail`, `timeout`,
   `build-failed` or `not-run`, the seconds, whether the disk cache answered, the first 30 lines of a failure, the tree id, the commit
   and the compiler's name and sha256. A target without an event is `not-run`, never `pass`. Verdicts: `PASS-FULL` (all proof targets
   of all workspaces ran and passed), `PASS-SCOPED` (no failure; the text says how many were not run), `FAIL` (a failure that main
   does not have; for main any failure), `FAIL-KNOWN` (every failure is also on main), `INCOMPLETE`, `NOTHING-RUN`, `QUERY-ONLY`,
   `ERROR` (the tool could not judge: nothing is claimed). `state/main.json` keeps the last known status of every target of main (a
   scoped run of main keeps the old entries of what it did not run); a failure is `new` unless main has it too (`unknown`, because
   main never ran it, counts as new). Files: `.proofs/results/STAMP-NAME.{txt,comment.md,json}` (`PROOFS_STATE` changes the
   folder). The comment is a draft to read; nothing is posted.

## The compiler

Bazel's tests need `rattle/build/rattle`. The tool uses one fixed binary, named with its sha256 in `pinned-compiler.txt`
(a file of the cache volume's `/compilers`); a run whose compiler has another sum is not judged. It is NOT built from the tree
under test. When a change reaches `rattle/compiler`, the result says so in plain words: a failure may come from a compiler that is
older than the tree (an expected message that changed, for example). `--compiler NAME` runs with another built compiler of the
volume (the result names it). Putting a new compiler into the volume and changing the pin is a pull request.

## The machine and the caches

Needs: Docker (or the wrapper in `PROOFS_DOCKER`), the image `proofs-bazel:9.3.1` (Bazel 9.3.1, Python 3.9+, git, user `dev`
uid 1001), and two volumes: `pw-cache` (repository cache `repo/`, `compilers/`, `locks/`; read-only in every run) and `pw-disk` (Bazel's
disk cache; writable only for `--main`, capped at 150 GB by Bazel's own GC). `--prime` fills `pw-cache` from the tree of main
with network (it runs the tree's repository rules with network, so only for a tree that maintainers have read) and writes one
`MODULE.bazel.lock` per stack workspace, so that a run needs no registry. A tree that needs something new then ends as `ERROR`
(not in the cache) until main has it. `PROOFS_VM_REPO` names a bare repository that holds the history, so that only a thin git pack is sent instead of the whole tree;
`PROOFS_HEAVY` names a wrapper that waits for a free place before it starts the container.

## Threat model: the tree may be hostile

The tree of HEAD runs only inside the container: `--network none`, `--cap-drop ALL`, `no-new-privileges`, a read-only root, 512 MB
`/tmp`, user `dev` (no rights), `--pids-limit 8192`, `--cpus`, `--memory` = `--memory-swap`. Mounted: the run's own fresh
volume, `pw-cache` read-only, `pw-disk` read-only (a stranger's tree cannot poison it; only `--main` writes it). Nothing of ours
is in the container: no checkout, no token, no key, no Docker socket. The host side runs only git on objects (`archive`,
`diff`, `ls-tree`, `pack-objects`), never anything of the tree. What a hostile `BUILD.bazel`, `.bzl`, repository rule, genrule or
test can do: run any code as `dev` in the container (read the cache volumes, fill its own disk until the watchdog kills it
(checked every five minutes, so the limit can be exceeded for that long), use its CPUs for the time limit, print any text), and
write any file in its own volume. It cannot reach the network, other containers' volumes, or the host. A kernel or Docker escape is
not defended beyond Docker's default seccomp profile. The result is read by `bep.py` in a second container (our text on stdin,
volume read-only, no network), but it reads files that the tree's code could have written: **a hostile tree can make its own result
look green or forge a failure message.** So the result of a tree that is not main says "a failure is evidence; a pass is not proof",
and a log excerpt is cut, stripped of control characters and fenced. A pass of this tool never replaces the checks that the
maintainers' own gate runs; it tells a person early which proofs a change breaks.

## Running it as a job of a self-hosted runner

What the tool needs, and what the runner must give it:
- **Events:** only `merge_group` and `push` to `main`, or a job that needs an environment with a required reviewer. Never `pull_request`
  from a fork or `pull_request_target`.
- **A runner that is thrown away:** an ephemeral runner (`--ephemeral`, one job, then it is deleted) on a machine whose disk is
  recreated per job, or a VM per job. It holds no secret; the job has `permissions: {}` and `contents: read` at most. The tool starts
  its own container, so the runner needs Docker: do not give the job the host's `/var/run/docker.sock` inside another container (that is
  root on the host); use Docker on the runner VM itself, or rootless Docker or Podman there (`PROOFS_DOCKER=podman`).
- **Persistent between jobs, read-only for the job:** the volumes `pw-cache` and `pw-disk`. Keep them on a separate disk that only
  the `main` job (`--main`) may write; prime `pw-cache` by hand (`--prime`) from a tree you have read.
- **Size:** 12 to 16 CPUs, 32 GB of memory; 100 GB of free disk for a scoped run, 200 GB for `--all` (120 GB are allowed for the
  run's volume plus the disk cache). Time: a small run is about 8 minutes, the hours limit defaults to 4.
- **Output:** the text on stdout is a summary for `$GITHUB_STEP_SUMMARY`; the exit code is the job's; `.proofs/results/*` can be
  uploaded as an artifact (no secret is in it). The tool never posts and never pushes.

## What it cannot do

It does not prove that the tree is sound: it runs what the tree's own proofs say, with a pinned compiler and a prover that the
tree under test could have changed (`antt/`, `rattle/` are part of the tree; a change there selects everything, but the checker that
runs is the tree's own). It does not build the compiler from the tree. It does not know a target that Bazel cannot see (a
`stack/` crate without a workspace is tested by `stack/test.sh`, not here). Targets of the other models (`arm64-model`,
`ptx-model`, `win-model`) are not run.
