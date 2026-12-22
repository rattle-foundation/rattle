# Contributing

This project is based on Anthropic's Rattle and on Open Rattle (see the [README](README.md#where-this-comes-from)). It takes contributions from people and from AI agents. As in the Linux kernel, everyone, maintainers included, sends changes for review, and a maintainer merges them. Your first pull request is welcome, and a mistake in it is fine: reviewers and checks will say what to change.

## Where to start

| You want to | Go to |
|---|---|
| Something small | Issues labeled [good first issue](https://github.com/rattle-foundation/rattle/labels/good%20first%20issue) |
| A big goal: new platforms, GPUs, research | [ROADMAP.md](ROADMAP.md) and the [tracking issues](https://github.com/rattle-foundation/rattle/labels/tracking) |
| To propose a big design | [An RFC](rfcs/README.md), as in Rust |
| To ask a question or say what you're working on | [Discord](https://discord.gg/AAUDYuWYb2), or comment on the issue |
| To learn AnTT first | [Your first proof](antt/docs/first-proof.md), then [the primer](antt/docs/primer.md) |
| To report a soundness or security bug | [SECURITY.md](SECURITY.md): privately, not in an issue |

## How a change lands

1. **Talk first for anything large.** Comment on the issue, or open one, and say what you plan, so nobody does the same work. A design that changes the language, a target or the trusted base starts as an [RFC](rfcs/README.md).
2. **Work on a topic branch** in your fork, one topic per branch, and open a pull request against `main`. Fill in the template.
3. **CI runs.** GitHub holds a first-time contributor's run until a maintainer approves it. The check is `ci` ([.github/workflows/ci.yml](.github/workflows/ci.yml)); run `python3 tools/check.py` first to see what it will say.
4. **A maintainer answers, reviews and merges.** We try to give a first answer within a day, even if it is only that somebody will read it. It is an aim, not a promise. A change to the trusted base, `.github/`, `tools/` or a rule of the project needs a `## Soundness` section, and the core team's review (see [GOVERNANCE.md](GOVERNANCE.md)). Answer review comments by changing the code or by saying why not. You stay the author.

Nobody pushes to `main` directly, maintainers included.

## Finding and taking work

Labels let you filter for what suits you:

| Label | Means |
|---|---|
| `area: ...` | The part of the tree: `area: compiler`, `area: proofs`, `area: library`, `area: tools`, `area: docs`, `area: windows` and so on |
| `size: small`, `medium`, `large` | How much work it is |
| `good first issue` | You can finish it in a day without knowing the compiler |
| `tracking` | A goal with several parts; the work happens in issues of their own |
| `after the core` | Welcome, and it comes after the compiler, the language, the proofs and the library |

To take an issue, comment on it. A maintainer assigns it to you, usually the same day. Tracking issues can't be taken: take one of their sub-issues. A maintainer may free an issue that has had no activity for 30 days. After a first small issue we point you to a real one in the same area, so that you do not stay with beginner issues.

Who reviews what is in [MAINTAINERS](MAINTAINERS), in the Linux kernel's format. Areas marked `Orphan` or `Planned` have nobody working on them: contribute there for a while and the core team can add you (see [GOVERNANCE.md](GOVERNANCE.md)).

## The rules

| Rule | Why |
|---|---|
| One logical change per PR, with tests or proofs | A reviewer must be able to hold it in their head |
| Each commit builds and passes on its own | So `git bisect` works |
| You must be able to explain every line, whoever or whatever wrote it | You are answerable for it in review |
| Say which tools helped, and how (see below) | Reviewers know what to look for |
| Trusted-base changes need the core team's approval and a soundness argument | One bug there can make false proofs pass |
| No key, token, password or key file in any commit; read keys from the environment | A key pushed to a public repo is public for good. `no_secrets.py` refuses it in CI (mark a test value `not-a-secret`) |
| Name things as Rust does: Rust's word, or a plain English one; never an invented name, brand or nickname | A newcomer reads what each thing is. [docs/project/NAMING.yaml](docs/project/NAMING.yaml) lists the words; `naming.py` refuses a new word or a retired name in CI |
| Licensed under Apache 2.0, like upstream | Inbound = outbound: what you send is licensed as the project is (see below) |

## Commit messages

Write them for someone reading `git log` in five years.

```
area: short summary in the imperative, under about 72 characters

Why the change is needed: what was wrong or missing, and how it
showed up. Then what the change does, and anything a reviewer
should check carefully. Wrap at about 72 columns.

Fixes #123
Reported-by: Name <email>
Assisted-by: Claude Code (claude-opus-5-5)
```

- `area` is the part of the tree: `antt`, `antt/elab`, `rattle/compiler`, `x86-model`, `docs`, `ci` and so on. `git log --oneline -- <path>` shows what others used.
- Say *why*. The diff already says *what*.
- `Fixes #N` closes the issue when the PR merges. Use `Reported-by:`, `Tested-by:` and `Reviewed-by:` to credit others.

## License of contributions: inbound = outbound

Like Rust, we take contributions under the project's own license, with no sign-off and no CLA. By sending a change you agree that it is licensed under [Apache 2.0](LICENSE), as section 5 of that license already says, and that you have the right to send it.

We don't use the Linux kernel's `Signed-off-by:` (DCO). A sign-off is a personal legal statement, and an AI agent can't make one; a rule that most commits here could not follow would be a rule on paper only. A `Signed-off-by:` line you add yourself is welcome but not needed. An agent never adds one.

## AI agents and AI-assisted work

AI-written code, proofs, tests and docs are welcome. The repo ships [AGENTS.md](AGENTS.md) and [skills](skills) for that purpose. We ask what the kernel asks: be open about the tool, and stand behind the result.

**Say what helped.** Add an `Assisted-by: Harness (model)` trailer naming the tool and the exact model, such as `Assisted-by: Claude Code (claude-opus-5-5)` or `Assisted-by: Antigravity (gemini-4-neon)`, and tick the box in the PR template with the same text. A bare tool name ("Antigravity", "Cursor") or a model with no version ("Claude", "Gemini") fails the trusted-base check, and so does an AI `Co-authored-by:` with no `Assisted-by:`. In the PR, say which parts the tool wrote, what you asked it, and how you tested the result. Spelling fixes, autocomplete and formatters need no note.

**Understand it.** If you can't explain a change in review, don't submit it. Maintainers may close unexplained or bulk-generated PRs without a detailed review.

**For agents fixing bugs**, follow these steps:

1. Read this file, AGENTS.md and the docs the task names, in full. Don't rely on keyword search alone.
2. Record the commit you started from.
3. Reproduce the bug before you fix it: a failing test, a proof that should not pass, a command and its output. If you can't reproduce it, stop and say so, rather than sending a guess.
4. Write the fix.
5. Run the checks (below) and show the fix works. If it doesn't, drop it and try again.
6. Commit with a message that explains the bug and the fix, and add `Fixes #N` if there is an issue.
7. **Say what you could not do.** If you could not build, test or reproduce something, write that plainly in the PR. Unverified reports cost reviewers the most time.
8. If the bug could let a false proof pass, or is a security hole, do not open a public issue or PR: hand it to your human, who follows [SECURITY.md](SECURITY.md).

Proofs are checked by AnTT, so a generated proof that passes is fine. A generated change to *what counts as a proof* is not fine without careful human review.

## Checks to run before a PR

The pull request check is `ci`: the repository's scripts, their tests, links, names, Windows paths, formatting and the notes. `python3 tools/check.py` runs most of it on your machine. It does not build AnTT or Rattle: what you changed there you run yourself, as in the table, and you say in the PR what you ran and what you did not.

| Change | Run |
|---|---|
| AnTT | `cd antt && ./devloop.sh --landing` (what CI runs, over an hour); plain `./devloop.sh` for the full gate |
| AnTT proofs or the standard library | `antt check` on the library you changed |
| Rattle compiler (built on x86-64 Linux; takes hours) | see [rattle/README.md](rattle/README.md#building-from-source) |
| Docs | Every command and output you show must come from a real run |

## The trusted base

[THREAT_MODEL.md](rattle/docs/THREAT_MODEL.md) and [AnTT's README](antt/README.md#trusted-base) say what is trusted. [CODEOWNERS](.github/CODEOWNERS) lists the paths, and it is the one list. Changes to them need the core team's approval, and the PR description needs a `## Soundness` section saying why the change is sound. The `trusted-base` check fails without it. The paths are:

- AnTT's kernels, core, elaborator, terms, formats and native extensions, its library (`antt/lib`), its tools and `devloop.sh`, `Cargo.lock` and the Rust toolchain pin
- Rattle's program logic, standard library contracts, compiler front end and driver, bootstrap, Bazel rules and reference
- The x86 and Linux models, their Lake file and every `lean-toolchain` pin
- All `third_party` folders, CI (`.github/`), `tools/`, the agent rules and the project's own rules (`GOVERNANCE.md`, `MAINTAINERS`, `SECURITY.md`, `LICENSE`, `NOTICE`)

## Conduct

Be kind and be direct. Criticize code, not people. Assume good faith in a newcomer, and in an agent's operator. Report abuse privately, through the channel in [SECURITY.md](SECURITY.md). The [Code of Conduct](CODE_OF_CONDUCT.md) has the rest.

## Syncing with Open Rattle

Changes from Open Rattle come in by a merge, as [docs/project/SYNC.md](docs/project/SYNC.md) says. Send changes that are good for both back to them as pull requests there.
