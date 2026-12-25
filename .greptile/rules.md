# Review rules

Read a change as its next maintainer would: first what it could break, then what it leaves untested. A pull request with nothing wrong deserves a short answer.

## What matters most here

1. **A false proof that is accepted.** The kernels, the elaborator, `antt/lib`, the compiler and the machine models are the trusted base (`.github/CODEOWNERS` lists it). A wrong refusal is a nuisance; a wrong acceptance is the worst fault this project can have.
2. **A program that behaves differently from its contract, or in silence from the same program in Rust.**
3. **A check that no longer checks.** Tests that skip, a CI job that does not start for the files it guards, an error that is caught and dropped.
4. **Input from outside** in `stack/`: lengths, depths, early ends, time limits.

## How to report

- Give the input, the file or the edit that goes wrong, and what happens then. "Might" without a case is not a finding.
- If the change is sound but its text claims more than was checked, say which sentence.
- A possible way to get a false proof accepted in code that is already on `main` belongs in a private report (`SECURITY.md`), so describe it in one general sentence and point there.

## What not to report

- Style, formatting, names, spelling and commit messages: CI checks them.
- Long proofs, or proof terms that could be shorter.
- Differences from Rust, Lean or Agda syntax in `.rt` and `.antt` files.
- Files under `third_party/`, unless the change edits them by hand.
