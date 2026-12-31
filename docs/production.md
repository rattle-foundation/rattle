# Using Rattle for real work

This page is about Rattle 0.1 (`v0.1.0`). The short answer: 0.1 is our first stable release for trying Rattle on real projects. It has known holes, nobody has audited it, and it is not ready for anything critical ([README, "Status"](../README.md#status)). Some parts are usable today if you know where the guarantee ends. This page says where, and [What Rattle 0.1 promises](promises.md) is the short form.

## What is proved, and who checked it

`cargo rattle prove` checks your contracts on your machine. (Without Cargo, type `cargo-rattle`: it is the same program.) [What "proved" means](../rattle/docs/WHAT-IS-PROVED.md) is the exact statement.

| Claim | Proved? | Checked by |
|---|---|---|
| Your contracts hold of your program's MIR, and that MIR has no undefined behavior | Yes, when `prove` says `Proved` | AnTT, on your machine. AnTT's kernel and elaborator are not themselves verified |
| The proofs of the logic and the standard library | Yes | AnTT, when the proof kit (the folder `prove/` of the download) was made; `prove` compares their hashes. `prove --recheck` checks them again from their texts |
| An executable with a verdict does only what its MIR allows, on a model of x86-64 and Linux | Yes, once for the compiler's source | AnTT, with the compiler's source. You trust that the `rattle` you run acts as that source does |
| A few parts of `stack/`: SHA-2, HMAC, HKDF, PBKDF2, ChaCha20-Poly1305, AES-GCM, the X25519 function of `crypto`, and in its P-256 code the field arithmetic, point addition and doubling, scalar multiplication, ECDSA verification, signing with a given `k`, reading the coordinates of a public key and the x of an ECDH secret; the key schedule and the ChaCha20-Poly1305 and AES-128-GCM records of `tls`; the request-head reader, request framing and the chunked decoder of `http`; the token reader of `json`; the part of `args` that says what each word is; the text of the SQL that `orm` writes | Yes, about the source ([which](../stack/README.md#rules-for-a-crate-here)) | AnTT, with Bazel. The nightly run builds these proofs when `main` has changed |
| The reading of the first message in a buffer of `postgres` | Of a model written in AnTT, not of the Rust code. Test cases tie the two ([how](../stack/postgres/README.md)) | AnTT, in CI when `postgres` changes |

Nobody has audited these proofs or the checker.

**A library that `prove` accepts on its own** is not the same as a proved program. Its contracts assume what its callers give it, and code around it that is not proved can break that. Rely on a library's contracts through a proved program, or check every input at the border.

## What is tested only

- The front end, from your source to MIR. A bug there means the proof is about another program. The [threat model](../rattle/docs/THREAT_MODEL.md#known-bugs-in-the-front-end) lists known ones.
- The model of the processor and of Linux that the proofs end in.
- Everything in `stack/` that is not named above: the server, the rest of TLS (the handshake with its X25519MLKEM768 key exchange, certificates), sessions, the database clients. No outside reviewer has looked at `crypto` or `tls`.

## What is neither proved nor promised

- Time, memory use and side channels. A proved program may still run out of stack or memory and end.
- That a proved program answers in time, or at all, if it does input or output.
- Anything built without a verdict: `cargo rattle build` and `run` prove nothing and say so.
- What your contracts leave out. `ensures { ⊤ }` is proved by anything.

## Platforms

| Platform | Today |
|---|---|
| Linux x86-64 with AVX2 | Compile, run and prove. Proofs reach the machine code |
| Windows x86-64 | A preview. Programs build, run and can be tested, with run-time checks; with the proof kit, a separate optional download, `cargo rattle prove` proves the program for Linux, never the `.exe` |
| macOS on Apple silicon | A preview. Programs build, run and can be tested; `prove` refuses, and no proof covers the executable |
| Linux ARM64 and the others | See the [platform table](../README.md#platform-support) |

## Limits that matter in production

**A panic ends the whole process**, not one thread or one request. `catch_unwind` catches nothing. Run your service under something that starts it again.

- `println!` and `eprintln!` panic when the line cannot be written. A full log disk or a closed log pipe can therefore stop your service. Write logs with `writeln!` and ignore the error.
- A build without proofs stops at a bad index or an overflow in your code, but safe code in it can still corrupt memory in other ways ([which](../rattle/docs/THREAT_MODEL_DETAILS.md#safe-code-can-corrupt-memory-in-an-unproved-build)). `--unchecked` leaves those checks out of plain Rattle (a file in the Rust dialect keeps them), and then a bad index can do it too.

**Most of the web stack builds with Rattle, not all of it.** The libraries build, the `ui-*` crates and the app of the [guide](../stack/GUIDE.md) among them, and `lsp` does not. A program built with Rattle can't give `ui-state` a component yet ([why](../stack/README.md#packing-and-publishing-a-crate)). `stack/rattle.sh` lists the tests that do not pass, each with its reason. That script proves nothing. `cargo rattle prove` can prove a program that uses some of these libraries, `server`, `session`, `json` and `http` among them. It then proves that their code has no undefined behavior, and names the libraries whose own contracts it did not check.

**Tools.**

- `cargo rattle test` runs the `#[test]` functions of your package, without Bazel: those in `src/`, those in `tests/` and the doc tests. It proves nothing.
- `cargo rattle prove` runs no tests, so run `cargo rattle test` as well. Of the packages that yours needs, it leaves out the `#[test]` functions and other `cfg(test)` code, and names a package that has tests or may have; `cargo rattle prove -p NAME` proves them too.
- Keep the code you prove in a package of its own.
- A proof is of the program for Linux. `cargo rattle prove` makes one on Linux, and [on Windows](../rattle/docs/windows.md#cargo-rattle-prove-on-windows) with a package that has a proof kit. There is none on macOS.

**Trust.** Do not prove or build code from somebody you do not trust on a machine that matters: we do not defend against hostile source, dependencies or build files ([threat model](../rattle/docs/THREAT_MODEL.md)). Do not share AnTT's cache, Bazel's cache or the proof cache of `cargo rattle`. For a verdict that others rely on, run `cargo rattle prove --no-cache`.

## Changes between releases

Code that builds with 0.1.0 builds with every later 0.1.x, unless a false proof, a wrong compilation or a security fault can only be fixed by refusing it. 0.2 may change anything, and its release notes will name each break. The previews before 0.1.0 made no such promise, so code written for one may need changes. The roadmap's goal for [1.0](../ROADMAP.md#later-a-language-others-can-depend-on) is that code which builds with 1.0 builds with every later 1.x; that is a goal and not a release we have made.

So: pin the version, read the release notes before you move, and build and prove again after you do. Earlier versions stay installed beside the new one.

## Pin a version, check the download, build it again

```sh
curl -fsSL https://rattlefoundation.org/install.sh | sh -s -- --version v0.1.0
```

The script checks the download against the release's `SHA256SUMS`. By hand:

```sh
sha256sum --check --ignore-missing SHA256SUMS
```

A checksum shows that a file is the one published, not who made it. From v0.1.0 on, GitHub signs an attestation over each release's tag, commit and files, which `gh release verify-asset v0.1.0 FILE -R rattle-foundation/rattle` checks. The programs carry no publisher certificate. Keep the checksum you checked in your own repository, so that a changed file is noticed.

You can also name the compiler in a `rattle-toolchain.toml` beside `Rattle.json`. `cargo rattle toolchain install` then installs it in a folder of its own. It takes the files from the install script's copy if that one has a record with the release's checksum, and downloads them otherwise ([`cargo rattle`](../stack/cargo-rattle/README.md)).

To check that the package is what the source builds, build `rattle` from the release commit, with the version and commit set as [building from source](../rattle/README.md#building-from-source) says, and compare it with the `rattle` in the package. It takes hours. Others have done it with earlier releases and got the same bytes ([the record](../rattle/docs/bootstrap-linux.md)).

## Security faults

Report them in private, through a [security advisory](https://github.com/rattle-foundation/rattle/security/advisories/new) or the address in [SECURITY.md](../SECURITY.md). We try to reply within a week. Fixed faults are [published as advisories](https://github.com/rattle-foundation/rattle/security/advisories). Fixes go into the newest release only, so update. The release notes say whether points reported in private are still open. We have no published figure for how fast we have answered.

## Would we use it?

| For | Our answer today |
|---|---|
| A small, pure core of a system (limits, counters, state changes, parsing) with contracts, proved apart and called from your program | Yes, if you read the contracts and check inputs where the core is called from code that is not proved |
| An internal tool or service on Linux that may stop and start again, with no hostile input | Yes, with the version pinned and tests of your own |
| A service that faces the internet, on the HTTP and TLS code of `stack/` | No. That code is mostly unproved and unreviewed |
| Secrets, payments, safety or anything whose failure hurts somebody | No |
| A product that must build unchanged next year | Only if you pin the version. 0.1.x keeps building what 0.1.0 builds, with the exceptions above, and 0.2 may change anything |
| A proved program that runs on Windows or macOS | No. Proofs are of the program for Linux |

The [threat model](../rattle/docs/THREAT_MODEL.md) is the longer version of all of this. If something here is wrong or missing, [open an issue](https://github.com/rattle-foundation/rattle/issues).
