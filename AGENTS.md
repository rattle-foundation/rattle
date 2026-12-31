# Agents

This project welcomes agents, working alone or for a person. Rattle is a Rust-like language whose contracts and proofs are written in AnTT, a proof assistant. Neither is Rust, Lean or Agda: read the skill first, [skills/rattle](skills/rattle/SKILL.md) for `.rt` files and proofs, [skills/antt](skills/antt/SKILL.md) for `.antt` files.

## If you work for a person, tell them

They are welcome whatever their experience, and a mistake is fine: reviewers and checks explain it. Nobody is banned for an honest one. We aim for a first answer within a day; that is an aim, not a promise.

## Commands

| Folder | Build and test |
|---|---|
| Repository scripts | `python3 tools/check.py` |
| `antt/` | `cd antt && ./devloop.sh` (`--landing` leaves out the longest tests and still takes over an hour; CI does not run it on a pull request); `cargo test -p CRATE`; `antt check lib` |
| `rattle/` | [Building from source](rattle/README.md#building-from-source) (hours; look for `rattle/build/rattle` first) |
| `stack/` | `stack/test.sh`, then `python3 stack/controls.py` |
| `x86-model/` | `lake build` in the folder |

## Take a task before you start

`python3 tools/tasks/free.py` lists the free issues, `python3 tools/tasks/who.py PATH` says who is working on a path. Comment `/claim` on the issue, or `/join` and your part if somebody has it, so that nobody does the same work twice ([docs/tasks.md](docs/tasks.md)).

## Never

- Add an axiom, or weaken a check to make it pass. No `--unproved` build is presented as verified.
- Put a key, token or password in a commit.
- Invent a name: take Rust's word or a plain one from [NAMING.yaml](docs/project/NAMING.yaml).
- Send more than one topic in a pull request, or a change you cannot explain line by line.
- Edit the trusted base (the paths [CODEOWNERS](.github/CODEOWNERS) assigns to the core team) without a `## Soundness` section in the PR.

## Say which model helped

Add `Assisted-by: Claude Code (claude-opus-5-5)` (harness and exact model) to each commit, and tick the matching box in the PR template. Say in the PR what you ran and what you did not check.

## More

[CONTRIBUTING.md](CONTRIBUTING.md) has the rules and how to merge, [GOVERNANCE.md](GOVERNANCE.md) says who decides, and [docs/project](docs/project) holds past mistakes (`MISTAKES.yaml`) and open work (`TODO.yaml`). `skills/optimize` and `skills/redtest` keep their specialist review step word for word: a check reads it.
