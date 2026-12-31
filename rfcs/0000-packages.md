- Start date: 2026-12-19
- RFC PR: (fill in after opening)
- Tracking issue: #69

# Summary

**`cargo rattle`** is a package manager for Rattle: a way to use other people's crates in a program. A package is an archive of source files with a manifest, `Rattle.json`. It brings no build file, and nothing in it runs when it is fetched. Our own Bazel extension reads the manifest, checks the archive's SHA-256, writes the build file itself, and proves the crates like your own. There is no registry at first, and no step needs a server of ours.

# Motivation

Rattle has no package manager ([the guide](../rattle/docs/GUIDE.md) says so, and the README names it as missing). A backend (#69) needs an HTTP parser, JSON and a router, and they shouldn't all have to live in this repository.

Two ways exist today, and neither is good enough:

| Today | What goes wrong |
|---|---|
| Depend on a Bazel module with Rattle crates, as [`tests/outside`](../rattle/tests/outside) depends on us | [The threat model](../rattle/docs/THREAT_MODEL_DETAILS.md#the-adversary) warns against it: "Any module that you depend on can run code that changes our rules or the checked results, even if you use none of its targets. So it can make any claim pass." |
| Copy the files, and write a build file for them | That is what the threat model advises. But nobody sees which version it was, what changed in the next one, or that two libraries need different ones |

So this RFC makes the safe way the easy one: it copies the files and writes the build file, with versions.

# Guide-level explanation

A program that wants the crate `http` lists it in `Rattle.json`, beside its `MODULE.bazel`:

```json
{
  "requires": {"http": "0.1.0"},
  "packages": {
    "http": {
      "version": "0.1.0",
      "from": "github.com/someone/http",
      "url": "https://github.com/someone/http/releases/download/v0.1.0/http-0.1.0.zip",
      "sha256": "9f2c…"
    }
  }
}
```

`MODULE.bazel` names that file once, and each package that the build files use:

```python
crates = use_extension("@rattle//bazel:crates.bzl", "crates")
crates.from_file(file = "//:Rattle.json")
use_repo(crates, "http")
```

Then it is a crate like any other:

```python
rattle_binary(
    name = "server",
    deps = ["@rattle//library/std", "@http//http"],
)
```

Building `server` proves `http` too, from its source. Nobody has to believe the author that it was proved.

While you work on both at once, give a folder in place of the URL: `"http": {"version": "0.1.0", "path": "../http"}`.

**To publish a package**, make a `.zip` archive with one folder, `NAME-VERSION` (like `http-0.1.0`), and put a `Rattle.json` at the root of that folder:

```json
{
  "name": "http",
  "version": "0.1.0",
  "rattle": "07649c6b7bb76336333f2376bc4f053b8fa17aec",
  "requires": {"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
  "crates": {
    "http": {"path": "http", "deps": ["std", "ascii"]},
    "http___testing": {"path": "testing", "deps": ["std", "http"]}
  }
}
```

Each crate's folder has the usual `src/`, `specs/`, `lemmas/` and `proofs/`. `rattle` is the commit that the author proved it with. It is a hint for when a proof no longer checks, and decides nothing.

**What to read before you use one.** The same as for any crate: its contracts and `specs/`, and not `proofs/`. For a package, `bazel run @http//:review` prints that part alone: the contracts, the `specs/`, the axioms, and the modules that its theorem leaves out. Given an older version too, it prints what changed in them. Other package managers can show you only all of the code that changed. Here an update can change 2,000 lines of code and proofs, and if no contract changed, and nothing that the contracts cite, it still promises what it promised before.

## The name

We follow Rust. Cargo runs any program named `cargo-NAME` on `PATH` as `cargo NAME`, so our command is the program `cargo-rattle`, run as `cargo rattle`, beside Rust's own `cargo`, which AnTT still uses. A package's code is crates, the index is a service that lists packages, and the Bazel extension is `crates.bzl`. The manifest is `Rattle.json`, after `Cargo.toml`, but in JSON: Bazel's Starlark reads JSON and has no TOML reader, and the lowercase `rattle.toml` already names a repository's settings, which a case-blind disk would confuse with `Rattle.toml`. The draft's name, Buzztail (a nickname of a small rattlesnake), was dropped on 2026-12-21 for a plain name a newcomer reads at once.

# Reference-level explanation

## What a package may have

The extension takes an allow-list, so that a package is data:

| Part | Rule |
|---|---|
| Files | Below each crate's `src/`, `specs/`, `lemmas/` and `proofs/`, only `.rt`, `.rs` and `.antt` files become visible to the build. A build file, a `.bzl` file or a symbolic link in one of those folders is an error. Whatever lies elsewhere in the archive is ignored |
| Archive | A `.zip` with the folder `NAME-VERSION`, at most 32 MiB, from an `https://` URL (or `file:///`) whose `sha256` matches. In Bazel 9.3.1, the tar reader links to files outside of the archive, and both readers write outside of it for an entry named `../x`, unless entries outside of one folder are skipped |
| `path` | Relative, with no `..` |
| A crate's settings | `deps`, `test_deps`, `axioms`, `const_eval`, `sliced`, `unproved`, `unproved_tests` and the limits on memory and threads. Any other key is an error |
| Foreign code | No `cc_deps` or `rust_deps`, and no `proved = False`. This can be its own RFC |

From this the extension writes one `BUILD.bazel` for each crate, with one `rattle_library` call. Strings from the manifest are quoted by the extension, and names have to be identifiers, so a manifest can't add a line to that file.

## Versions

- A version has three numbers. `requires` gives the least version that will do. One with the same first number is taken to be compatible, or with the same first two if the first is 0.
- A program has one version of each package.
- **The build doesn't choose versions, and only checks them.** The program's `packages` has to list every package that is needed, also indirectly. If one is missing or too old, the build stops and prints the line to add. `packages` in any manifest but the program's own is ignored.

So `Rattle.json` is the lock file as well. A new release by someone else can't change a build.

Taking the least version that each `requires` asks for, and the highest of those for each package, gives one answer, as Go's [minimal version selection](https://go.dev/ref/mod#minimal-version-selection) does. That is not always the smallest set: the `requires` of a release that was later passed over still count. It also never tries a newer release to get round a conflict, so it can refuse where another choice would fit. So the later command can fill in `packages` without a solver.

### What a change means for the version number

When a new release is published, the smallest allowed version bump depends on how its public API, contracts, specs, and trust boundary changed compared to the previous release (an author may always choose a larger bump, never a smaller one):

| Bump | Allowed changes (examples) |
|---|---|
| **Breaking** (`1.4.2` → `2.0.0`, or `0.1.0` → `0.2.0`) | Removing or changing a public item's signature; adding or tightening a `requires` clause; weakening or removing an `ensures` clause; weakening `panics_only_if`, `total_if`, `io`, or `limited_to`; editing a definition in `specs/` used by a public contract or changing a public lemma's statement (even when the contract text on the function is unchanged); dropping `#[total]` or `#[never_panics]`, or adding `#[unconfined]`; requiring more from an externally implemented trait; or newly performing IO, calling foreign code, or assuming an axiom (including through a dependency). |
| **Feature** (`1.4.2` → `1.5.0`, or `0.1.0` → `0.1.1`) | Adding a new public item; removing a `requires` clause; adding an `ensures` clause where there was none; marking an existing function `#[total]` or `#[never_panics]`; or a contract change accompanied by a checked refinement proof (below). |
| **Patch** (`1.4.2` → `1.4.3`, or `0.1.0` → `0.1.1`) | Private code, internal proofs, and comments that leave every public signature, contract, spec definition, and trust boundary unchanged. |

When several rows apply, take the largest bump; a refinement for callers does not discharge the obligations of existing trait implementers (so adding an `ensures` clause to a method on an externally implemented trait is breaking, not a feature).

Five boundary cases:

1. **Same promise in different words (`result ≡ n + 1` → `result ≡ 1 + n`, or renamed parameters):** breaking unless backed by a checked refinement proof. Without a proof, a tool can only compare text.
2. **A stronger promise (`requires { n < 9 }` → `requires { n < 10 }`, or a stronger `ensures`):** breaking by default, **feature if a checked refinement proof covers every contract clause** (`requires`, `ensures`, `panics_only_if`, `total_if`, `io`, and `limited_to`) — specifically, every input satisfying the old preconditions satisfies the new ones, and for those inputs the new postconditions, panic/totality bounds, and IO/effect limits imply the old ones (see [`maraca diff --prove`](https://github.com/apenugon/maraca/blob/dfd6b5c/src/diff.rs) for one implementation that discharges `requires`/`ensures` obligations in AnTT). When a `specs/` definition changes, it stays breaking unless (a) every public contract using that definition, directly or through other specs, when read with the new definitions, is proved to refine the old contract read with the old definitions, and (b) if the changed definition is itself public and may be named in callers' own contracts, the new definition is proved equivalent to the old one.
3. **Contract preservation vs. downstream proof scripts:** a feature (minor) release promises that callers' proved *contracts* still hold semantically; it does not promise that a caller's handwritten proof script still finds its way without repair (for example, if a tactic takes a different path with a new `ensures` or unfolds a spec definition directly). A feature release may ask for a proof to be repaired, not for callers' code to fail a contract check (aside from ordinary name collisions such as a glob import colliding with a newly added public item).
4. **Correcting a wrong contract:** breaking, unless case 2 applies — if the old contract was proved, it was true and callers may rely on it. If an *assumed* contract (foreign code or an axiom) turns out to be false, a new version number is not enough: the old version should be yanked, since downstream proofs may rest on something untrue.
5. **A proof that fails under a newer Rattle compiler:** no new version number. Because the package source did not change, verification status belongs in a per-compiler record alongside the release rather than in a bumped version.

## Which project a `requires` means

An archive is never changed, so what it says about its dependencies names the project, not only a word. Every entry of a package's `requires` does so (what a program writes in its own is [still open](0000-package-index.md#unresolved-questions)):

```json
"requires": {"hex": {"version": "0.1.0", "from": "github.com/rattlery/seeds/hex"}}
```

The left side is the name in the code, today the package's name. `from` is the project's address. `crates.bzl` goes on refusing `requires` until what a name in it means is settled.

- **An address** is a host name, then a path, in lowercase, with no `https://`, port or version. On a code host the path is the owner, the repository and, if the package is not at its top, the folders to it. Any host will do. An address has one spelling, since the build and the index compare it: the path has only lowercase letters, digits, `-._~` and `/`, so no `%`, with no empty, `.` or `..` part, no part that ends in `.git` and no `/` at the end. An address is at most 200 characters. So a folder whose name has a space, a `+` or a non-ASCII letter has no address on a code host, and it has to be renamed before a new version can be listed from there.
- **Who vouches.** The repository does, unless the address is under an index's own domain, such as `example.org/sse_events` for an author with no account elsewhere. Then that index does, and it shows which of the two it is.
- **The check.** The `packages` entry of a required package has a `from` too, and it has to be the same, or the build stops. A build only compares the two: that the archive really comes from there is [the index's check](0000-package-index.md#package-file).
- **One name, two projects.** If two `requires` use one name with different `from`, the build stops, since a program has one entry per name. The message names both packages and both addresses, because the user can't fix either of them.

A different `sha256` doesn't mean a different project.

## Names

A crate is known by its name alone, so two crates in one program can't share one ([`rules.bzl`](../rattle/bazel/rules.bzl) has a TODO on it). Until crates have ids, we recommend naming a package's crates after it: `http` for the main one, and `http___` and more for any other, such as `http___codec`. Code can still give it a short name: `use http___codec as codec;`. `http_codec` stays allowed, since packages use it already, and a crate may have another name altogether, such as `csr` in a package `rattle_graph`.

The three underscores say whose crate it is. One doesn't: the crate `json_codec` of a package `json` has the same name as somebody else's package `json_codec`.

The whole form is `[owner__]package[___crate]`:

- `__` and `___` each appear at most once, and always in this order.
- No part has an underscore at its start or end, or two in a row. A `-` counts as an underscore, as in a crate's name.

So a name can be read in only one way: `http__codec` is the package `codec` of an owner `http`, and `http___codec` is the crate `codec` of the package `http`. `a__b__c`, `a___b__c` and `a___b___c` don't fit the form. In one index, two packages that follow it can't bring crates of one name. The name of a new package has to follow it, as `package` or `owner__package`.

This RFC has no owners in names, but an index may have them, so `__` in a package's name is kept for an owner. An index without owners can refuse it, and the tools that all indexes share take it.

In an index, a crate's name has at most 64 characters ([the rules of the index](0000-package-index.md#package-file)). That is the whole name, so the owner, the package and the crate share them. A package's name can have 64 too, so one with more than 60 leaves no room for a `___crate`.

The form of a crate's name isn't a rule, because too many packages don't follow it. Of 3,379 packages in one index, apenugon counted 1,455 (43%) with a crate named otherwise. In a registry in Bazel's format, about 50 of 120 modules had no library named after the module ([#706](https://github.com/rattle-foundation/rattle/issues/706)).

The reserved names stay a rule: a package or crate can't take the name of one of the seven crates that come with `std` (`core`, `os`, `access`, `global`, `alloc`, `heap`, `std`). The optional crates in `library/` (`arena`, `bump`, `gpu`, `half`) stay free to use, and `rules.bzl` stops a build if one of them meets a package crate of the same name in one program.

So two packages may bring crates of one name. apenugon found 330 crate names in more than one of those packages, and no dependency tree with two of a name, though such a tree could hardly have been published. Aureliolo found a package and one that it depends on which both had a crate `keys`, and no program that used both. Refusing the pair would have stopped programs that work. Instead:

- `rules.bzl` already stops a build in which two crates of one name meet, and names both targets.
- `cargo rattle add` warns when two packages bring a crate of the same name. It names both packages and who asked for them, and still adds the package.
- `add` prints the crate names that differ from the package's name, so that nobody gets a `json` without being told.

The cost is that a clash shows when somebody adds or builds, and not when a package is published. A program that needs both crates of one name can't have them until crates have ids. A clash with a crate of your own program is an error, as it is today.

## Finding packages

At first you find the URL yourself. Later an index can be a Git repository with one JSON file for each package: its versions, URLs and hashes. A new version is a pull request there, and CI checks that the archive has that hash and that its name is the author's to use. A copy of it works as well as the original.

## Steps

Each is one PR, or a few:

1. `bazel/crates.bzl` with `path` alone: the allow-list, the written build file, and the rule on names. Tests for each refusal, and a program that uses a package, next to `tests/outside`. `bazel build --nobuild` is enough for most of them.
2. `url` and `sha256`.
3. The check of `requires`, with its `from`, once what a name in it means is settled.
4. `review`. A build already writes each crate's contracts to a file for the crates above it, but for the compiler to read. This needs a form for people.
5. The index, and the command `cargo rattle`: `cargo rattle add http` fills in `packages`, `cargo rattle update` takes newer versions, and `cargo rattle review` is step 4 under a shorter name.

# Soundness and the trusted base

**What becomes trusted.** `crates.bzl`, which is part of our build rules, and so in a place that is trusted already. Bazel's JSON decoder, and its check of SHA-256. The threat model trusts Bazel and SHA-256 today.

**What stops being trusted.** The build files and Bazel code of whoever wrote a library, for anyone who would have used it as a Bazel module.

**Why no false proof passes.** A package's crate goes through `rattle_library` like one in this repository, with its own source, so AnTT checks it in your build. The extension never takes a checked proof from a package. What a verified build guarantees is about every run of the whole program, so it rests on each crate below, wherever its files came from.

**What it doesn't solve.** The author of a package can still mislead a reader, as the threat model says of any dependency: with a weak `ensures`, with a macro that declares items in your crate, or with text that looks unlike how it parses. `review` shows what to read, but someone has to read it. And SHA-256 says that the archive is the one you chose, and not that its author is honest.

A package with axioms can't hide them: our rules already ask that a crate lists all those of its dependencies, and the verdict prints them.

# Drawbacks

- **Each program proves its dependencies again.** That costs time, and for a large library a lot. Sharing checked proofs would mean trusting whoever made them.
- **You write `packages` by hand until step 5.** The errors say what to write, but it is still copying.
- **One version of each package in a program.** A large program can get stuck between two libraries that need incompatible versions of a third.
- It ties packages to Bazel, as everything that is proved is today. The manifest is plain JSON, so another tool could read it.

# Alternatives

- **Bazel modules, with a registry of our own.** This is the least work, since a [Bazel registry](https://bazel.build/external/registry) can be a folder of files, with versions and hashes. But each package would then bring Bazel code that runs in your build, and could make any claim pass. For a language whose point is the proof, that is the wrong default.
- **Cargo and crates.io.** Cargo knows nothing of contracts and proofs, and its packages may have build scripts and procedural macros that run on your machine. Rattle has neither.
- **TOML for the manifest.** It is nicer to write by hand and allows comments. But Bazel's language decodes JSON and not TOML, so it would need a parser that we'd have to trust. `antt-project.json` is JSON as well.
- **Do nothing.** People will use Bazel modules, because they work, and the warning is one paragraph in a long page.

# Prior art

| System | What we take | What we don't |
|---|---|---|
| [Go](https://go.dev/blog/supply-chain) | The least versions, one file that fixes the build, and no change without an edit | The checksum database. It tells everyone if a version's contents ever change. An index in Git does part of that |
| [Zig](https://nesbitt.io/2026/07/09/unboxed-zig.html) | URLs with hashes, no registry, and a manifest that is data | `build.zig`, a program of each dependency that runs in your build |
| [Lean's Lake and Reservoir](https://chains.proj.kth.se/lean-reservoir.html) | An index that only points at sources | Manifests in Lean, which can run any code, and a lock file that pins commits with no hash of the files |
| Cargo | `requires` with compatible versions | Build scripts, and a solver |
| [Bazel's registry](https://github.com/bazelbuild/bazel-central-registry) | An index that takes new versions as pull requests | See the alternatives |

One lesson from GitHub: the archives that it makes for a tag have no promise of stable bytes, and in January 2023 their [checksums changed](https://github.blog/changelog/2023-01-30-git-archive-checksums-may-change) for a while. A package's archive should be a file that its author uploads to a release. The docs have to say this, and the index can require it.

# Unresolved questions

To settle here:

- Is it right that a package can't bring foreign code at first? The sockets of #69's stage B1 call the kernel, so they might have to stay in this repository for longer.
- How soon do crates need ids? Until then, a program can't use two crates of one name together.
- Libraries of AnTT alone, such as the HTTP grammar of #155, need an `antt_library` and a `rattle_logic` in place of a `rattle_library`. Should they be in the first version?

Can wait:

- Files that aren't code, such as test data.
- Owners in names, such as `acme__http`, and whether an owner is the same in every index. The [confusable key](0000-package-index.md) of the index RFC (V2) reads a run of underscores as one, so there `acme__http` and `acme_http` count as one name.
- Two projects with one short name in one index: see [question 10 of the RFC for the index](0000-package-index.md#unresolved-questions).
- Signatures, and who may publish under a name.
- Sharing checked proofs, and whom to trust for them.

# Revisions

- 2026-12-19: first draft.
- 2026-12-19: the name Buzztail.
- 2026-12-21: names that follow Rust: `cargo rattle` (the program `cargo-rattle`), `Rattle.json`, `crates.bzl`, and the name of the package index.
- 2026-12-19: step 2 takes a `.zip` with one folder, as above.
- 2026-12-27: each `requires` says which project it means, with `from` (#706). The code still has the old form.
- 2026-12-28: naming crates after the package is a recommendation and no longer a rule, and only the names of the seven crates of `std` are reserved (#706). `crates.bzl`, `cargo rattle publish` and the index's validator no longer require the prefix (#976, #980). All three refuse a crate's name with `___` unless the package's own name stands before it. The seven names are reserved in the code since #893, and the warning and the printed names of `add` are in `main` since #888.
- 2026-12-28: `http___codec` is the recommended form for a package's other crates, and the name of a new package follows `[owner__]package`, with no other two underscores in a row and none at its end (#706). This change is text only: `crates.bzl` and `cargo rattle publish` take such crate names already, and no tool checks the rule on package names yet.
