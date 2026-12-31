# Rattle on macOS

The compiler runs on Apple silicon and makes native ARM64 programs for macOS 15 or later. **Nothing about these programs is proved**: no model of macOS or of ARM64 reaches the executable, so `cargo rattle prove` refuses to run on a Mac. To prove the contracts of your code, run it on [x86-64 Linux](WHAT-IS-PROVED.md); that proof is about the program built for Linux.

You need macOS 15 or later on Apple silicon and Python 3.11 or later for `cargo-rattle`. The Python that the Xcode Command Line Tools install is older; take one from [python.org](https://www.python.org/downloads/macos/) or Homebrew. Check with these three commands.

```sh
uname -m
sw_vers -productVersion
python3 --version
```

## Download and install

A release that has a Mac download lists `rattle-aarch64-macos.tar.gz` on the [releases page](https://github.com/rattle-foundation/rattle/releases). To install it for your own user, with no `sudo`:

```sh
curl -fsSL https://rattlefoundation.org/install.sh | sh
```

It compares the download's SHA-256 with the release's `SHA256SUMS` and with the site, checks each file against the list inside the archive, and unpacks into `~/.rattle`. `--uninstall` removes it again.

To do it by hand, take the archive and `SHA256SUMS` from the release page:

```sh
grep ' \*\{0,1\}rattle-aarch64-macos.tar.gz$' SHA256SUMS | shasum -a 256 -c - &&
    tar -xzf rattle-aarch64-macos.tar.gz &&
    cd rattle-aarch64-macos && shasum -a 256 --quiet -c SHA256SUMS && kit="$PWD"
```

The download is **not signed by Apple and not notarized**. A browser marks it as quarantined and macOS may then refuse to start the compiler. Only after both checks above have passed, you can remove the mark with `xattr -dr com.apple.quarantine "$kit"`. A checksum from the same page as the download cannot tell you who made it.

The Mac package of a release is built from its own commit: the release's commit plus the Mac port, on a branch beside the release's tag. The package's `VERSION` file names both (`commit` and `base`). The files of the port that this page names, under `rattle/bootstrap/macos/`, are in that commit.

## Build and run a first program

Keep `rattle`, `libantt_facade.dylib`, `library/` and `cargo-rattle` together. After the installer, `cargo-rattle` is on your `PATH` and `kit` is `$HOME/.rattle/current`. The ad hoc signature checks the executable's bytes. It cannot tell you who built it. Check the commit and `target arm64-macos` in the version line.

```sh
codesign --verify "$kit/rattle" &&
    "$kit/rattle" --version &&
    printf 'Compiler folder: %s\n' "$kit"
```

Make a project outside the compiler folder. The script runs directly with Python, so you don't need Rust's Cargo for this.

```sh
work=$(mktemp -d "$HOME/Rattle demo.XXXXXXXX")
cd "$work"
python3 "$kit/cargo-rattle" new --no-agents hello
cd hello
python3 "$kit/cargo-rattle" run --compiler "$kit"
```

After the note that nothing was proved, the program prints `Hello, Rattle! Twice 21 is 42.` Edit `src/main.rt` and repeat the last line to run your changes. To check the project and run an optimized build of the same program, stay in `hello`.

```sh
python3 "$kit/cargo-rattle" check --compiler "$kit"
python3 "$kit/cargo-rattle" build --release --compiler "$kit"
file target/release/hello
./target/release/hello
```

Expect `Mach-O 64-bit executable arm64` and the same answer. [`cargo-rattle`](../../stack/cargo-rattle/cargo-rattle) calls `rattle build --unproved --target arm64-macos` and adds `-O3 --whole-program` for release.

If you call the compiler yourself, **pass the target explicitly**. The host in `--version` is the Mac, but the default target, first in `--print target-list`, is `x86_64-linux`.

## Test

`cargo rattle test` runs the `#[test]` functions of your package's libraries and of `tests/`, then the doc tests. A Mac builds a program of tests from each crate's MIR, and compiles the standard library anew each time, so it takes longer than on Linux. `test --release` is not there on a Mac yet. Tests prove nothing.

```sh
python3 "$kit/cargo-rattle" test --compiler "$kit"
```

## What works and what does not

- **Projects.** `cargo rattle new`, `add`, `check`, `watch`, `build`, `run` and `test`. The compiler builds a whole program from source. `check` builds the selected programs and checks any remaining libraries with a temporary program; neither `check` nor `watch` runs it.
- **System calls.** The port's runtime translates Linux calls to Darwin's `libSystem`. Its native tests exercise files, clocks, threads, sockets, child processes and calls from C into Rattle. C code can call a Rattle function through a pointer, not by its name: a build exports no name. There is no separate `os::macos` with contracts for these calls yet.
- **Numbers.** A program has macOS's error numbers, flags and signals where Rust's `std` has them, and `cfg` says macOS. What only Rattle's `std` has, such as `std::os::linux` and `io::Errno`, keeps Linux's numbers (`rattle/bootstrap/macos/NUMBERS.md`).

## What is missing

| Gap | What is true today |
|---|---|
| Proofs | None for a Mac program. `cargo rattle prove` exits with 1; use x86-64 Linux. An AnTT verdict in a source build covers MIR, not instruction selection, the Darwin runtime or the Mach-O writer. The [ARM64 model](../../arm64-model/README.md) covers part of the instructions |
| A signed download | Not signed by Apple, not notarized |
| Intel Macs, macOS before 15 | Not supported |
| `cargo rattle test --release` | Refused. `contracts`, `try`, `fuzz` and `build --shared` are refused too. `build` checks a library that no program uses, and writes no file of it |
| Stack of a function that C calls | At most 384 KiB, for it and all that it calls; a function that needs more ends the program as a stack overflow does. On a stack that C made, such as a coroutine's or a signal handler's, with less than that left, code can write past its end without stopping (`rattle/bootstrap/macos/README.md`) |
| Polymorphic recursion without end | A generic function that calls itself with a larger type each time, to a depth that only the run knows, is not built: ARM64 code has a copy of a function for each type, and the build stops with `arm64: the program uses its functions with too many types`. `rustc` refuses such a program too |
| `cargo rattle fmt` | Not in the Mac preview: the package has no `rattle_format` |
| Speed of builds | The standard library is compiled with each program: the package has its sources, not built crates |
| C libraries of your own | `cargo rattle` links none. The Mac tests link small ones with `rattle` itself (`--image`) |
| Tests the port skips | `rattle/bootstrap/macos/exceptions.json`, among them tests of Linux's own system calls |

## Where the Mac is checked

The Mac tests run on GitHub's Apple silicon runners. The package workflow builds the archive twice, requires the same bytes, and installs it on a Mac without a checkout.

## If it fails

Run the diagnostics against this copy. They check the dynamic library, look for the standard library and try building and running a new project. The proof check is skipped on macOS.

```sh
RATTLE_COMPILER="$kit/rattle" python3 "$kit/cargo-rattle" doctor
```

| Symptom | What to check |
|---|---|
| `uname -m` says `x86_64` | On an Apple silicon Mac, open Terminal without Rosetta. The package doesn't support Intel Macs. |
| Python is too old | Put Python 3.11 or later first on your path, or give its full path in place of `python3`. |
| `dyld` can't load `libantt_facade.dylib` | Restore the library beside the compiler from the same run. If macOS blocks a download, check its origin before running it. |
| Missing standard library | Check for `library/std/src/lib.rt` inside `$kit`. The Linux and Windows packages use prebuilt interfaces instead. |
| `cargo-rattle` says it needs Python 3.11 | `python3` is the older one of the Command Line Tools. Install a newer one and run the installer again. |

When reporting a problem, include the Mac and Python versions, compiler commit, exact command and smallest example that fails. [Issue #32](https://github.com/rattle-foundation/rattle/issues/32) tracks the port. [Ethan (@ethaenall) integrated the native bootstrap](https://github.com/rattle-foundation/rattle/pull/294) on top of xymoxy’s port and the other contributors’ work. See also the [whole-function hardware checks](https://github.com/rattle-foundation/rattle/pull/293) and [Mach-O table readback](https://github.com/rattle-foundation/rattle/pull/507).
