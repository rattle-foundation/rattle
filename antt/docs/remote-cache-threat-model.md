# A check on another machine

**74.37%** is the mean share of modeled units with unchanged inputs
across 50 hypothetical full checks on `main`. It includes work that CI
already skips. It says nothing about time saved.

On the same PR heads, **0 of 259,547 job seconds** met the stricter
test below. No dispatched proof or test job in the sample mapped to a
wholly unchanged input group. Mixed groups accounted for 10,181 seconds.
Individual targets could still match. This measurement cannot predict
the benefit of a store. The proposal below is unbuilt.

## What the pull requests ran

I matched the 50 merges in [#732](https://github.com/rattle-foundation/rattle/pull/732)
to GitHub Actions runs, following up on
[#449](https://github.com/rattle-foundation/rattle/issues/449), now part of
[#14](https://github.com/rattle-foundation/rattle/issues/14).
Run this from a full clone with Python 3.10 or newer. It reads Git and
the [job snapshot](proof-reuse-jobs.json) offline.

```sh
python3 tools/ci/proof_job_reuse.py
```

| Job group | Jobs | Seconds | Seconds in mixed groups | Seconds in wholly unchanged groups |
| --- | ---: | ---: | ---: | ---: |
| Rattle proof shards | 61 | 141,382 | 0 | 0 |
| Rattle test shards | 39 | 105,792 | 0 | 0 |
| AnTT quick tests and shards | 11 | 9,701 | 9,701 | 0 |
| AnTT release and library checks | 2 | 1,749 | 0 | 0 |
| Stack tests | 20 | 923 | 480 | 0 |
| Total | 133 | 259,547 | 10,181 | 0 |

Only 25 PRs had such jobs. On those 25 the full check model gives
96,049 of 126,345 units unchanged (76.02% mean per merge). Keeping
the job population and rule fixed gives 0 of 133 jobs unweighted and
0 of 259,547 seconds weighted. The change from 74% reflects selection
and a stricter unit of comparison. Weighting alone cannot explain it.

The [counter](../../tools/ci/proof_job_reuse.py) uses the five input
groups below. Each shard is a subset of its group. Without an inventory
of the inputs and timings of every target in that shard, credit its
elapsed time only if **every** modeled unit in the group is unchanged.
The same rule covers the affected stack crates, the quick and sharded
AnTT crate tests and the directories checked by the release job. Count
the release job once, including the build, setup and warm check. Never
multiply seconds by the number of checks or assume equal cost per unit.
Crediting every mixed group instead gives 10,181 of 259,547 seconds
(3.92%). Neither figure measures hits or bounds real savings.

Four PRs (#629, #650, #679 and #702) account for all 247,174 seconds
of nonempty Rattle shards. The model drops every Bazel unit on each.
For example, #702 touched `rattle/bazel/step_cache_test.sh`, inside
the compiler input tree. Even a test script there costs the whole
group. Measuring per-target inputs on those runs would tell more than
adding further documentation changes to the sample.

### How to audit the sample

* On 28 December 2026 I queried GitHub under
  `repos/rattle-foundation/rattle/`. For each second parent in the
  window below I used `actions/runs?event=pull_request&head_sha=SHA&per_page=30`.
  All results fit one page per head. Keep the newest successful
  `.github/workflows/ci.yml` run (all 50 heads matched). This excludes
  three older cancellations and one older success. The PR number comes
  from the merge subject. The script checks the full head SHA and
  compares the changed paths from the branch point with those of the
  eventual merge. They agree for all 50. The merge and first parent
  supply the input model. The temporary checkout and base at run time
  could have differed.
* For each run use `actions/runs/ID/jobs?filter=all&per_page=100`.
  I checked the returned length against `total_count` and each job's
  run ID, head and completed status. Keep only the run's final
  `run_attempt` (eight runs reached attempt 2). Of 1,319 records,
  44 belonged to earlier attempts and 744 more were skipped. The
  snapshot gives these counts per run and lists each remaining job as
  ID, name, conclusion, `started_at`, `completed_at` and optional log
  marker. All 531 succeeded. The counter rejects duplicate IDs.
* [The matrix](../../tools/ci/bazel_select.py) creates a job even
  for zero targets. For every Rattle shard named `1 of 1` I checked
  `actions/jobs/ID/logs` for the selector's empty result. All ten
  (#667, #688, #697, #710 and #715, both kinds) had it. Their 1,320
  seconds stay in total CI time only. The other 388 jobs outside the
  model took 91,308 seconds. They include compiler builds, Lean,
  selection, lint, script tests, planted bugs and the final gate.
* Sum finish minus start per job in UTC. Missing endpoints exclude
  a job from both sides of the timed comparison (none here). Parallel
  jobs each contribute their own elapsed time. No steps, queue waits
  or run totals are added. The mapped jobs cover 259,547 of 352,175
  seconds (73.70%). These are runner durations including overhead.
  Measuring time saved needs paired runs with and without reuse,
  including transfer and verification costs.

## Repeat the full check count

Across all 50 merges, **187,936 of 252,693** units had unchanged
inputs. The median share was 99.72%, the range 0% to 100%. The coarser
mean was 54.15%. Both means clear the original 50% threshold in #449.

From the repository root with Git, Python 3.10 or newer and full history, run

```sh
python3 tools/ci/proof_reuse.py --ref 248870d637339ce4f33873c161db01575895f483 --merges 50
python3 tools/ci/proof_reuse.py --ref 248870d637339ce4f33873c161db01575895f483 --merges 50 --json
```

The default is the latest 50 merges on local `main`. The first merge here was
`cdcad788bce062c56d3ffd54cd0b7bb4f2ad16c1`, on top of
`048e406777c1a8384e21da0a3c3956a25852c596`. The last was the commit in
the commands. [The counter](../../tools/ci/proof_reuse.py) takes
`git log --first-parent --merges` and compares each merge with **its own**
first parent by `git diff-tree -r --no-renames -z`. A rename touches both
paths. The comparison includes conflict resolutions. A direct commit
between merges belongs to the next base. Each comparison assumes a full
successful run of that base is available. No older result is sought.

| Change, first matching row | Merges | Unchanged / units | Mean | Coarse mean |
| --- | ---: | ---: | ---: | ---: |
| AnTT crates or kernels | 1 | 85 / 5,054 | 1.68% | 1.29% |
| Standard libraries | 0 | | | |
| Compiler, bootstrap, Bazel support or x86 model | 9 | 755 / 45,485 | 1.66% | 1.66% |
| CI tools, main workflow or shared actions | 6 | 20,086 / 30,324 | 66.24% | 66.24% |
| Documentation or tools only, including other workflow files | 21 | 105,974 / 106,128 | 99.85% | 75.90% |
| Stack or benchmarks only | 9 | 40,899 / 45,486 | 89.92% | 77.05% |
| Other | 4 | 20,137 / 20,216 | 99.61% | 1.56% |

### What counts as one

The denominator is the full set below at each merge, even where the
pull request would have skipped a job. The two outputs give every merge.
The JSON also gives the five counts separately for each merge.

| Unit | At the tip | Unchanged over the window |
| --- | ---: | ---: |
| Bazel test outside the proof suite | 4,624 | 171,694 / 231,200 |
| Bazel proof selection | 335 | 12,392 / 16,750 |
| AnTT crate's tests | 26 | 1,216 / 1,300 |
| Release AnTT check of a directory | 4 | 173 / 193 |
| Stack crate's tests | 65 | 2,461 / 3,250 |

* Read the BUILD files of each Git tree as syntax. Count test rules and
  the variants in [program_test](../../rattle/tests/defs.bzl), including
  baseline, interpreter and optimized runs where enabled. Expand the test
  loops and file globs in this sample. Include the test made by
  `antt_library`. Leave out manual tests except the members of
  `//compiler:proved`. Count those once under proofs, along with
  `//compiler:verdicts` and the rules in the stack Bazel workspaces
  (including aliases), following [the selection](../../tools/ci/bazel_select.py).
  A proof unit here can build many proofs.
* Map changed paths to the nearest package with [reach.py](../../tools/proofs/reach.py).
  Follow tracked links and reverse package edges from BUILD labels,
  including `@rattle`. Any changed input costs the whole package and all
  dependents. Changes to the checker, `antt/lib`, the compiler, its
  [build inputs](../../tools/ci/compiler.py) including `rattle/library/core`,
  or a `.bzl` file cost all Bazel units. The roundtrip test also reads
  source files anywhere under `rattle/`.
* Follow workspace members and local Cargo path dependencies, including
  dev dependencies, with [the planner's](../../tools/ci/plan.py) reverse
  walk. Use the crate list and edges from `stack/test.sh` with
  [stack_scope.py](../../tools/ci/stack_scope.py). Charge changes in
  `docs/templates/project-yaml/` to `antt-cli` (its template test) and
  `rattle/examples/http/grammar/` to `stack/http` (the heads and spec
  checks), including reverse dependencies. Count each directory
  checked by the release AnTT command in `ci.yml` once. The everyday spec
  check joined during the sample. A change to that workflow, its setup
  actions, the planner or the step list drops all groups.

This is a static estimate. It does not reproduce the issue's earlier count
of 4,783 or measure actual cache hits. It excludes individual Rust test
cases, planted bugs, script jobs and Lean builds. The rules for reading
the trees are fixed at the measuring version. The script runs neither
historical code nor Bazel. New macros, computed labels, changes in rule
semantics and undeclared reads can escape this model. It assumes stable
external inputs, tools, options and platform, including a byte-identical
checker for unchanged build inputs. A freshly linked executable with a
different build stamp can miss every time.

The package estimate is optimistic about hidden reads and pessimistic
about changes within a package. For example, a benchmark file in the
root package can cost the dependents of the bootstrap target even when
no rule reads that file. The **coarse** column additionally drops all
Bazel units on any edit in any Bazel workspace, all stack crates on any
stack edit, and all AnTT crates on a non-documentation AnTT edit. It
leaves 136,822 units. These are two estimates under the stated assumptions,
not guaranteed bounds. Even counting only Bazel proofs gives 73.98% and
54.00% respectively.

Each merge has equal weight in the mean. The pooled count weights each
unit equally. Neither measures CPU time. One compiler verdict can cost
more than hundreds of small tests, and the PR planner already avoids
work. Before relying on a store, compare its proposed hits with fresh
checks, record action durations and transfer costs, and measure savings
on the jobs actually selected. Never use the estimator to skip a check.

## What would travel

A digest can identify bytes. Anyone who can replace both a file and its
digest can supply a false `accepted`. Even a valid signature says who
vouched for the result. Independent assurance still requires checking.
[What accepted says](what-accepted-says.md) explains what the local
cache already asks the reader to trust. [Signed object files](parallelism.md)
explains why a signature on one kernel verdict would leave most of an
elaborated module uncovered.

Only a successful whole check with a complete input manifest and a clean
`accepted` verdict can populate the remote cache or satisfy proof reuse.
Both writer and reader must verify zero holes and zero unexpected
assumptions. AnTT can exit 0 with `accepted:with-holes` under
`--allow-holes`. Never store or reuse that verdict.

Encode each record as a fixed-order array in
deterministic CBOR, with definite lengths, shortest integers and no
floats, tags or duplicate entries. Use byte strings for file contents,
digests and path components. Reject noncanonical encodings. Version 1
would have these records in order.

| Record | Fields in order |
| --- | --- |
| Request | Format version, repository, workspace, unit kind, target, source manifest, read manifest, tools, invocation, platform |
| Result | Request digest, whole-session exit status, verdict, axioms and foreign assumptions with statement digests, trust report, limits reached, output manifest |
| Attestation | Version, request digest, result digest, repository, source commit, workflow revision, run ID, writer identity, key ID, policy epoch, expiry |

Use SHA-256 of the encoded record with a distinct fixed prefix for each
kind (`rattle/request/v1`, `rattle/result/v1`, `rattle/attestation/v1`).
The request digest is the lookup key. The writer signs the attestation
digest. The commit identifies provenance separately so unrelated edits
can still hit. The reader must establish the request independently.

* A manifest is sorted by logical path, each entry giving path, kind,
  mode, length and SHA-256 of the exact bytes. Cover every source text,
  generated term, contract, proof, imported module, mount,
  `antt-project.json`, lockfile, build rule, `include_str!` or binary
  include, plugin and native extension read transitively. Record link
  resolutions, directory listings, absent lookups and ordered search
  paths where they affect resolution. Include interface and unfolded
  body reads, order and scope if any finer trace is used. An unknown
  read makes the unit ineligible. A writer-supplied list alone cannot
  establish completeness.
* Tools name the checker and compiler executable digests, linker build
  IDs, `antt.kernel_build`, source revisions, toolchain and linked
  libraries. Invocation names the working directory, ordered arguments,
  effective defaults, features, allowed axioms, proof mode, budgets and
  relevant environment. The platform names host and target triples,
  CPU features, OS and ABI. Exclude non-hermetic runs and secrets.
* The output manifest covers **all** bytes used later, including module
  headers, kernel items, elaborator tables, record packs, reports and
  diagnostics. Bind assumed items and cache provenance transitively.
  A successful row inside a failed session cannot stand for success.
  Reject both `accepted:with-holes` and `accepted:with-axioms` on
  upload and lookup, regardless of exit status.

## Who can write and what can go wrong

Only a protected, successful push workflow on this repository's `main`
could publish. Start clean, pin the builder and dependencies, run without
imported verdicts, and keep signing and upload credentials out of the
build. A separate publisher verifies the workflow identity, revision,
event, ref and result before signing immutable objects. Limit its grant
to that namespace. A compromised builder or signing service can still
attest to a lie. Revoke the key, advance the policy epoch, discard affected
entries and rerun clean. Keep independent release checks.

A PR, including a same-repository PR, gets read access only, enforced
by the service. No signing, upload, overwrite, deletion or promotion,
even via a PR-scoped cache or a later privileged job. Use a trusted
base reader isolated from PR code. A PR cannot choose trusted keys,
workflow or policy. Publish only data every reader may see.

| Failure | Reader action |
| --- | --- |
| Forged verdict, replaced pack or swapped key | Require an allowed signature and match the entire chain from local request through every output before decoding or installing anything. |
| Omitted flag, include or extension | Recompute the input closure in an immutable snapshot. Reject incomplete evidence or a different invocation. |
| Replay, downgraded format or stripped signature | Pin minimum version and epoch, permitted writers and builds, check expiry and revocation. No unsigned fallback. |
| Eviction, corruption, oversized payload or slow store | Bound bytes, decompression, time and retries. Treat failure as a miss, run locally and fail the job if that check fails. |
| Path traversal, symlink or time-of-check/time-of-use race | Fetch by digest into private staging. Reject absolute paths, parent components, aliases, links and special files. Verify and consume the same open bytes against immutable inputs. Publish atomically only in a separate namespace. |

## What the user sees

Keep remote material out of ordinary local cache directories. Default
`cargo rattle prove` must never print an unqualified `Proved` on the
strength of a remote result, even on a later local hit. An explicit
opt-in could report **Accepted by CI** with the writer, run, build,
reused units, assumptions and outstanding local checks. Preserve that
distinction in quiet mode, JSON, status records and downstream results.
AnTT must name trusted modules, keep `clean` false and never mark
imported items as locally kernel checked.

For a fresh answer, disable remote reads and start from source with
`antt check --no-cache` or `cargo rattle prove --no-cache`, retaining
the stated trust in the toolchain and proof kit. The
[Rattle threat model](../../rattle/docs/THREAT_MODEL.md) still applies.
The existing [remote execution job](../../docs/ci.md) rejects remote cache
hits. This study changes no verdict, cache, permission or CI gate.
