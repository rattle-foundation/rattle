# Security and soundness

For a proof assistant, the worst bug is a soundness bug: AnTT says something is proved when it is not. We treat those as security issues.

## What counts

- AnTT admits a false theorem, or a proof that should fail.
- The cache reuses a result it should have checked again, so a broken proof passes.
- A bug in the trusted base (see [CONTRIBUTING.md](CONTRIBUTING.md#the-trusted-base)) that could make a check pass wrongly.
- A Rattle program whose proved property does not hold when it runs.
- Ordinary security bugs too, such as a crash or code execution caused by reading a crafted file.

## How to report

Report it privately. There are two ways, and the first is the better one if you have a GitHub account:

1. Open a [security advisory](https://github.com/rattle-foundation/rattle/security/advisories/new) on this repository (GitHub's private vulnerability reporting: only the core team can read it).
2. Write to **rattlesecurity@gmail.com**. This is for people without a GitHub account, and for services that report by mail. A core maintainer reads it. If you'd rather not send the details in clear text, leave them out of the first mail and ask for another way.

Please include the smallest input you can that shows the bug, the commit you used, and your platform.

Please don't open a public issue or pull request for a soundness bug before we have had a chance to look at it. We will try to reply within a week, work on a fix with you, and credit you unless you'd rather not be named.

## Bugs that are also upstream

Most of this code comes from [anthropics/rattle](https://github.com/anthropics/rattle), so a bug here is often a bug there too. Reports of such bugs are welcome here. We fix them here, and tell that project where it takes reports.

Reports may come from people, from AI agents, or from both working together. Please say which, as for any contribution.
