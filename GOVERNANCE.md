# How this project is run

This project is a group of volunteers. It is not a registered foundation or any other legal entity: it owns no money, signs no contracts and employs nobody. It lives on GitHub in the organization `rattle-foundation`. This file says how decisions are made. It is short on purpose: rules are added when there are people to use them.

## Who decides

The **core team** decides, by simple majority: more than half of the votes cast, one vote for each member, in the open, on the pull request or issue. The team is the GitHub team `@rattle-foundation/core`. **@AlxcBTW** is its lead: the lead calls a vote, counts it, and decides a tie. Its members are @AlxcBTW, @DavidNiessen and @PrivacyOnion. Every decision is taken in public, on the pull request or issue.

Nobody changes the [trusted base](CONTRIBUTING.md#the-trusted-base) alone. That list includes `.github/`, `tools/`, the agent rules and the project's own rules, and each change to it needs the approval of a member who did not write it. There is one exception, for when [nobody answers](#if-nobody-answers). Every owned path in [CODEOWNERS](.github/CODEOWNERS) belongs to the team, not to a person, and the lead's own changes go through pull requests and checks like anyone else's.

| Question | Who decides | How |
|---|---|---|
| Does a pull request merge? | A member of the core team | Every check green. Somebody else's pull request is read whole before the merge; a member's own needs no second person, unless it touches the next row |
| Does a change to the trusted base merge? | The core team | Another member's approval (or [nobody answers](#if-nobody-answers)), and a `## Soundness` section that holds up ([the list](CONTRIBUTING.md#the-trusted-base)) |
| Does an RFC get accepted? | The core team, after comments on the pull request | [rfcs/README.md](rfcs/README.md) |
| Project direction and the roadmap | The core team, in the open | [ROADMAP.md](ROADMAP.md) and its issues |
| Changing this file, `MAINTAINERS` or `CODEOWNERS` | The core team | A pull request with the approval of every member, its author counted, merges at once. Otherwise it stays open for at least seven days and needs the approval of a majority, its author counted |

## Becoming a member

| Step | How you get there |
|---|---|
| Contributor | Your first merged pull request |
| Reviewer | Several merged pull requests in an area and some useful reviews there |
| Core team member | Months of sound judgement on what merges. A member proposes you, you agree, and the team votes. Nobody is named in `MAINTAINERS` without their agreement |

A member leaves by saying so, or by a vote of the others after thirty days without a word.

AI agents can contribute, but `MAINTAINERS` and the team name people. A person answers for what they approve.

## Disagreements

Talk it through on the issue or pull request. If that does not settle it, the team votes. Make your case in writing.

## If nobody answers

If no other member has answered 24 hours after the lead asked for an approval on the pull request, the lead may merge it alone, when

- every check is green, the proofs among them;
- the pull request says that nobody else has read it, and why it could not wait;
- the others can still say no: for seven days after the merge, one member's objection is enough to take the change out again until the team has voted.

A fix for a security hole need not wait the 24 hours. The exception never covers this file, `MAINTAINERS` or `CODEOWNERS`, nor a change that another member has objected to.

## If the lead is away

If the lead is silent for 30 days, the other members decide by majority. If there are none, the project is stalled, and the Apache 2.0 license lets anyone carry the work on. We would rather it went on here: becoming a member is how you prevent that.

## Open Rattle and Anthropic's Rattle

This project is based on Anthropic's [Rattle](https://github.com/anthropics/rattle) and on [Open Rattle](https://github.com/openrattleorg/rattle). It is not affiliated with or endorsed by either. Changes from Open Rattle come in by a merge ([docs/project/SYNC.md](docs/project/SYNC.md)). We keep `LICENSE`, `NOTICE` and every notice of others whole, and `FORK-CHANGES.yaml` lists every upstream file we changed.

Contributions stay Apache 2.0, inbound = outbound, with no CLA.
