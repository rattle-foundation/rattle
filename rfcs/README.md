# Rattle RFCs

Big changes start as an RFC (request for comments): a short design document that people discuss before anyone writes the code. The idea comes from [Rust's RFC process](https://github.com/rust-lang/rfcs), scaled down for a young project.

## When you need one

| Change | RFC? |
|---|---|
| A new target, OS model or processor model | Yes |
| A new language feature, or a change to what a contract means | Yes |
| A change to the trusted base that changes what is trusted | Yes |
| GPU, accelerator or Python/PyTorch design ([#41](https://github.com/rattle-foundation/rattle/issues/41), [#43](https://github.com/rattle-foundation/rattle/issues/43)) | Yes: each starts with a design note |
| Bug fixes, proofs, tests, docs, refactors | No: open a PR |
| Not sure | Ask on the issue |

## How it works

1. Comment on the tracking issue that you are writing one, so effort isn't split.
2. Copy `0000-template.md` to `0000-short-name.md`, fill it in, and open a PR that adds only that file.
3. Discussion happens on the PR. Change the text as the discussion settles things; keep a list of what changed under "Revisions" at the end.
4. A maintainer decides: **accepted** (the PR merges, and the file is renamed to the PR number, e.g. `0031-ptx-backend.md`), **postponed**, or **declined** (closed, with the reasons). Accepted means "we want this, roughly this way", not "it must be done exactly so".
5. Implementation then lands as ordinary PRs that link the RFC. If the work shows the RFC was wrong, amend it with a follow-up PR.

An RFC may be written by a person, an agent, or both. The rules in [CONTRIBUTING.md](../CONTRIBUTING.md) on disclosure and licensing apply as to any PR.

## Index

Some of the older notes have bare numbers in their text that don't fit the issues here: `#16` in the one on Windows is meant for Windows, and our #16 is about proving a large crate. The links below are to ours.

| RFC | Subject | Tracking issue |
|---|---|---|
| [0058-front-end](0058-front-end.md) | A front end and UI library | [#35](https://github.com/rattle-foundation/rattle/issues/35) |
| [0672-target-identity](0672-target-identity.md) | What a proof covers on each target | [#661](https://github.com/rattle-foundation/rattle/issues/661) |
| [0000-antt-agent-tools](0000-antt-agent-tools.md) | AnTT run reports for editors and agents, over MCP | None yet |
| [0000-diagnostic-index](0000-diagnostic-index.md) | A versioned index of the diagnostics of one AnTT run | None yet |
| [0000-environment-changes](0000-environment-changes.md) | `env::set_var` and `env::remove_var` | None yet |
| [0000-gpu-compute](0000-gpu-compute.md) | GPU compute: kernels, contracts, what a proof covers | [#41](https://github.com/rattle-foundation/rattle/issues/41) |
| [0000-https](0000-https.md) | HTTPS with TLS 1.3, in small steps | [#35](https://github.com/rattle-foundation/rattle/issues/35) |
| [0000-llvm-backend](0000-llvm-backend.md) | An unproved LLVM backend, for more targets | [#34](https://github.com/rattle-foundation/rattle/issues/34) |
| [0000-macos-target](0000-macos-target.md) | macOS on Apple silicon, as host and target | [#787](https://github.com/rattle-foundation/rattle/issues/787) |
| [0000-ml-accelerators](0000-ml-accelerators.md) | TPU, Trainium and Inferentia, through StableHLO | [#41](https://github.com/rattle-foundation/rattle/issues/41) |
| [0000-package-index](0000-package-index.md) | An index of packages | [#28](https://github.com/rattle-foundation/rattle/issues/28) |
| [0000-packages](0000-packages.md) | `cargo rattle` and packages | None yet |
| [0000-ptx-backend](0000-ptx-backend.md) | Compiling kernels to PTX | [#41](https://github.com/rattle-foundation/rattle/issues/41) |
| [0000-processes](0000-processes.md) | Starting another program: what a proof may claim | [#91](https://github.com/rattle-foundation/rattle/issues/91) |
| [0000-python-interop](0000-python-interop.md) | Calling proved Rattle code from Python | [#43](https://github.com/rattle-foundation/rattle/issues/43) |
| [0000-source-validation](0000-source-validation.md) | Checking the source against the MIR after every compile | none yet |
| [0000-wasm-target](0000-wasm-target.md) | WebAssembly with WASI | [#34](https://github.com/rattle-foundation/rattle/issues/34) |
| [0000-windows-target](0000-windows-target.md) | Windows x86-64, as target and host | [#30](https://github.com/rattle-foundation/rattle/issues/30) |

An accepted RFC is renamed to its PR number (step 4), so only 0058 and 0672 are accepted so far. The files that still start with `0000-` are proposals.
