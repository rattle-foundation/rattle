# cargo rattle

`cargo rattle` makes, builds, runs, tests and proves Rattle packages, and adds and publishes them. It is one Python script
that starts the compiler of a [downloaded package](#start-a-program), and it needs Bazel only in a
project that is a Bazel module.

New to packages? [GUIDE.md](GUIDE.md) goes from an empty folder to a published package, in order. New to proofs? [Your first proof](../../rattle/docs/FIRST-PROOF.md) goes from the download to a proved function in fifteen minutes. To go from a downloaded compiler to a running program, read [Start a program](#start-a-program). This page is the reference.

The commands, by what they are for:

```console
$ cargo rattle new NAME          # start a package in a new folder (`init`: in this one)
$ cargo rattle run [-- ARGS]     # build the program with its dependencies, and run it
$ cargo rattle build             # build, with no proofs (`check` makes no program, `clean` removes target/)
$ cargo rattle watch             # check again each time that you save a file, and say what is proved
$ cargo rattle test [FILTER]     # run the #[test] functions and the doc tests; it proves nothing
$ cargo rattle bench [FILTER]    # time the programs in benches/, as cargo bench and criterion do
$ cargo rattle fuzz list|run|tmin  # feed the programs in fuzz/fuzz_targets/ generated inputs, as cargo fuzz does
$ cargo rattle fmt [PATH..]      # lay out the source with rattle_format, as cargo fmt does (--check, --stdin)

$ cargo rattle prove             # prove the package's contracts for x86_64-linux, with the compiler package's proof kit
$ cargo rattle antt-lsp          # serve proofs/ to an editor, as a language server (Linux only)
$ cargo rattle status            # list each function: proved, unproved, no contract, or foreign and assumed
$ cargo rattle contracts         # each function's signature and contract (--message-format json for tools)
$ cargo rattle locate-project      # where Rattle.json is (--workspace, --message-format plain)
$ cargo rattle doc [--open]        # pages of the public items, with their comments and contracts
$ cargo rattle strength          # say for each public function whether its contract fixes the result
$ cargo rattle proof-status      # print the `proved` mark that rattle.toml declares; it checks nothing (`status` does)

$ cargo rattle add NAME[@VERSION]  # write the entry that an index has for a package
$ cargo rattle add ADDRESS[@VERSION]  # look up a package by its `from` address in the index
$ cargo rattle add URL           # download an archive, and write its entry with its sha256
$ cargo rattle add --path DIR    # use a package's folder, in place of the entry of that name,
                                 # and add the folders that its `packages` name by path
$ cargo rattle audit [FOLDER]    # check locked packages against the index for yanks and hash drift
$ cargo rattle remove NAME...    # take dependencies out of Rattle.json, as cargo remove does
$ cargo rattle update            # move the entries to newer compatible versions
$ cargo rattle search TEXT       # search an index by name and description
$ cargo rattle tree [FOLDER]     # print the dependency graph, as cargo tree does (in a workspace also -p, --workspace)
$ cargo rattle metadata [FOLDER] # the package and its dependencies, as JSON
$ cargo rattle lock [FOLDER]     # write Rattle.lock.json; --locked checks that it is current
$ cargo rattle vendor [PATH]     # copy every dependency's source into the repo, as cargo vendor does

$ cargo rattle pack [FOLDER]     # make NAME-VERSION.zip; print its sha256
$ cargo rattle publish [FOLDER]  # check a package against the index's rules; print its entry
$ cargo rattle yank NAME VERSION REASON  # the entry that yanks a version (`unyank` takes it back)
$ cargo rattle owners NAME       # list or change the owners of a package in the index
$ cargo rattle move NAME ADDRESS  # the entry that moves a package to a new `from` address

$ cargo rattle completions SHELL  # a script that completes cargo-rattle: bash, zsh, fish, powershell
$ cargo rattle doctor [--quick]  # say what is missing for building, running and proving; --json for tools
$ cargo rattle toolchain install|update|link|list|default|show|which|uninstall  # keep several compilers, choose one
$ cargo rattle guide [--agents]  # print the guide for coding agents; --agents writes AGENTS.md into a package
$ cargo rattle try [FOLDER]      # how much of a Cargo project builds with Rattle, and what stops the rest
$ cargo rattle import-bazel      # make Rattle.json from a Bazel project's BUILD files
$ cargo rattle install --path DIR  # build a program; put it in ROOT/bin (`uninstall` removes it)
```

The design is [RFC 0000-packages](../../rfcs/0000-packages.md). AlxcBTW's [`rattle/bazel/crates.bzl`](../../rattle/bazel/crates.bzl)
is the other way to use a package: Bazel reads its manifest as data, checks the archive's sha256, and proves the crates
from their source.

Short names for commands, and the choice of an index, go in
[`.rattle/config.toml`](#settings).

## Install

It is in the compiler package that you [download](#start-a-program): put the unpacked folder on `PATH`. Cargo runs any
program named `cargo-NAME` there as `cargo NAME`, so `cargo rattle new hello` works. Without Cargo, run
`cargo-rattle new hello`; both forms do the same. It needs Python 3.11 or later and nothing else. From a checkout of this
repository, put `stack/cargo-rattle` on `PATH`, or link the file `cargo-rattle` in it into `~/.cargo/bin`.

The package has two files where the repository has one: `cargo-rattle` is [`starter.py`](starter.py), and the
program is `cargo_rattle.py` beside it. Python compiles the file that it is given anew at each start, which is half
the time of a short command, so the starter keeps the bytecode in `__pycache__` in that folder, and uses it only
if it was made from these very bytes of the program. Nothing is kept in any other folder. If you can't write there
(a package that root installed), each start compiles as before; whoever installs it can run
`cargo-rattle --version` there once, with the Python that will be used.

**On Windows**, the package holds `cargo-rattle.exe`, which starts the program with your Python, so the above works there
too. A checkout has no such file, and there `cargo rattle` does not find the script: on Windows, Cargo looks
on `PATH` (and in `~/.cargo/bin`) for a file named `cargo-rattle.exe`, and only
for that, so a `cargo-rattle.cmd`, `.bat` or `.py`, or the bare script, is not
found (`find_external_subcommand` in Cargo's `src/bin/cargo/main.rs`). Run
the script with Python 3.11 or later:

```console
> python path\to\cargo-rattle add URL
> py -3 path\to\cargo-rattle pack
```

The first argument `rattle` that Cargo adds is optional, so these are the same
commands as `cargo rattle add URL` and `cargo rattle pack`. `add` takes
`file:///C:/dir/pkg.zip` as well as `https://` URLs.

Two files here shorten that. `cargo-rattle.cmd`, kept beside the script, runs it from a
Command Prompt as `cargo-rattle new hello` (it finds `python\python.exe` beside it, then `py`,
then `python`, in the folders of `PATH` only and never one under the current folder, which a cloned
project could fill. A `py` that cannot start a Python 3.11 or newer is passed over for a `python.exe`, when there
is one; a probe before the real run decides that, never the exit code of the run. `launcher.rs` below does the same and skips empty and relative `PATH` entries; if `PATH` is close to the 8,191 characters that `cmd` reads in one line, the `.cmd` stops with a message from `cmd`: use the `.exe` then). It cannot make `cargo rattle new hello` work, because Cargo does not find a
`.cmd`. For that, build `cargo-rattle.exe` from [`windows/launcher.rs`](windows/launcher.rs), a
one-file program of about 250 KB that starts the script:
`rustc --edition 2021 -O -C panic=abort windows\launcher.rs -o cargo-rattle.exe`. Put it and the script in the
same folder, on `PATH`. A Windows without Python needs one: either install it
(<https://www.python.org/downloads/>), or unpack the embeddable package of Python 3.11 or later
into a folder `python` beside `cargo-rattle.exe`, which both files look for first (10 MB).
To look for a Python takes up to a second, so `cargo-rattle.exe` keeps the one that it found in
`__pycache__\cargo-rattle.python` beside it, and looks again if `PATH`, the `py.exe` or `python.exe` there, or that
Python changes. If you want it to look again for another reason, such as a newer Python, delete that file.
Cargo itself is not needed for `cargo-rattle new hello`, only for `cargo rattle new hello`.

## Start a program

`new`, `init`, `build`, `run`, `check` and `clean` need no Bazel and no checkout of this
repository. They need the compiler as a package that anyone can download: a folder with `rattle`
(`rattle.exe` on Windows) and `std/`, the standard library already compiled
(the release page has them as `rattle-x86_64-linux.tar.xz` and
`rattle-x86_64-windows.zip`, and for Macs with Apple silicon `rattle-aarch64-macos.tar.gz`, see
[Rattle on macOS](../../rattle/docs/macos.md); on Windows the proof kit that `prove` needs is a separate download,
`rattle-x86_64-windows-prove.zip`, unpacked in the same folder). Unpack it anywhere and:

```console
$ cargo rattle new hello
     Created binary (application) `hello` package
       Wrote AGENTS.md, CLAUDE.md, GEMINI.md for coding agents (`--no-agents` leaves them out)
$ cd hello
$ cargo rattle run
   Compiling hello v0.1.0 (/home/you/hello)
    Finished `dev` profile target(s) in 0.32s
note: nothing was proved, so the program comes with no guarantee.
...
     Running `target/debug/hello`
Hello, Rattle! Twice 21 is 42.
```

`new` writes five files and the notes for coding agents (below), and nothing else: `Rattle.json`, `src/main.rt` (a function `double` with a
contract, and a `main` that calls it and is marked `#[unconfined]`, because it prints), `proofs/Lib.antt`
(the line that turns on the default tactic), `.gitignore` (`/target`) and `.gitattributes`, which keeps `*.antt` and `*.rt` at LF line ends where Git would write CRLF
(AnTT reads no CRLF). With those, `cargo rattle prove`
ends in `Proved` at once ([Prove a package](#prove-a-package)). `new PATH --lib` writes
`src/lib.rt` instead, and `init [PATH]` does the same in a folder that exists, keeping the files that
are there (it writes `proofs/Lib.antt` only where it also writes the source, and never over a `proofs/` that exists): without `--bin` or `--lib` it goes by `src/` (`lib.rt` or `lib.rs` makes a
library, `main.*` or neither file a program, and both make both). A package name is lowercase letters, digits, `-` and `_`, starting with a letter (`--name` gives one
when the folder's name is not). The crate of `my-app` is `my_app`, as in Cargo.
The compiler reserves `crate`, `extern`, `self`, `super` and `use`. In a folder called
`use`, for example, run `cargo rattle init --name use-tools`.

**For coding agents.** `new` and `init` also write `AGENTS.md` (what Rattle is, the loop `check`, `prove`, `status`,
the three mistakes that everybody makes, and the rule not to weaken a contract to get a `Proved`), and `CLAUDE.md`
and `GEMINI.md`, which hold one line that imports it, because Claude Code and Gemini CLI do not all read `AGENTS.md`
([checked in December 2026](https://agents.md): Codex, Cursor, Copilot and Windsurf read it, Aider only with
`--read AGENTS.md`). The line `Wrote ... for coding agents` says so, and `--no-agents` leaves the files out. The notes
send the agent to `cargo rattle guide`, which prints the full guide ([for-agents/GUIDE.md](for-agents/GUIDE.md)): the
files of a package, the loop, how a contract sees values, the usual messages, and two examples that a test builds and
proves. In a package that exists, `cargo rattle guide --agents [PATH]` writes the same three files, and never over one
that is there. The package of the compiler does not hold the repository's skills, so the guide is part of `cargo-rattle`
itself.

**Which compiler.** Every command that runs one takes, in this order: `--compiler PATH` (the folder, or its
`rattle`; `doctor` takes no `--compiler`), `+NAME`, `$RATTLE_COMPILER`, the toolchain that the nearest `rattle-toolchain.toml` or `toolchain
default` names ([Toolchains](#toolchains)), the `rattle` of the package that `cargo-rattle` itself lies in
(a link to the script is followed), the `rattle` on `PATH` (with `std/` beside it, also through a
link), then an unpacked package called `rattle-x86_64-linux` or `rattle-x86_64-windows`
beside this script, in `~/.rattle`, in `~/Downloads` or in `~`. A zip that was unpacked twice
(`rattle-x86_64-windows\rattle-x86_64-windows`) is found too. So a new package that you unpack beside an older
install builds with its own compiler when you run its `cargo-rattle`; `doctor` says which other one is on `PATH`. `$RATTLE_STD` names another `std/`.
The current folder and the folders above it are never searched, and neither is an empty or relative
entry of `PATH` (on Windows the system's own search would take a `rattle.exe` from the current
folder): whoever clones a project must not start a compiler that lies in it. If a package does lie
there, the command does not start it and names the exact `--compiler` line to use if you trust it.
With no compiler at all it says where to get one and stops. The compiler folder is only read, so it
may be read-only.

**The manifest** is the `Rattle.json` that `pack` reads:

```json
{
  "name": "app",
  "version": "0.1.0",
  "crates": {
    "app":       {"path": ".", "deps": ["std", "app_greet", "app_shout"]},
    "app_greet": {"path": "crates/app_greet", "deps": ["std"]},
    "app_shout": {"path": "crates/app_shout", "deps": ["std", "app_greet"]}
  }
}
```

While you work on several packages at once, `packages` can name their folders, like
`"http": {"version": "0.1.0", "path": "../http"}`. A folder outside the package is nobody else's, so
`pack` writes `requires` into the archive in its place: the version of each such package whose crate
is in `deps` or `test_deps`, as `cargo publish` keeps the version of a path dependency. Where the
entry has a `from`, or the index has one for that version, the requirement is `{"version", "from"}`.
A crate of another package is named by its own name,
which need not be the package's: `publish` looks it up in the crates that the index lists for each
`requires` (the index is asked by `publish` alone: make the archive of such a package with `publish`, since
`pack`, which asks no index, may give other bytes). An entry
with `features`, `optional` or `default_features` is left as it is, and `publish` refuses it.

A crate with `src/main.rt` (or `.rs`) is a program, one with `src/lib.rt` a library, and one with
both is two crates, the library and a program above it (below). A package and its crates may be named `arena`, `bump`, `gpu` or `half`, after the optional
crates of Rattle's library, which `cargo rattle` does not have. A name in `deps` is a crate of the standard library or another crate of the
project, which is built before the crates that need it, and a circle is refused. A key that nothing reads,
such as Cargo's `dependencies`, a misspelled `optional` or a `url` beside a `path`, gets a warning, and the build goes
on: a manifest has no format number, so a key of a later version looks the same. A manifest may also
have `packages` (see `add`), each with a `path`, or a `url` and `sha256`: the crates of those packages
are crates of the project, by their names. An archive is checked as `vendor` checks it, unpacked into
`target/packages/NAME-VERSION`, and kept beside that folder. Nothing there is trusted: each build
checks the archive's `sha256` against the entry and the folder against the archive, and fetches or
unpacks again what differs (`--offline` forbids to fetch). The same goes for `target/debug`, `target/release`
and their `.fingerprint` folders: a link or a pipe in them, which a cloned project can ship, is removed before the
build (the link, never what it leads to), so no output of the compiler is written through it and no read of it
never ends. A download is made as `add` makes one: at most 32 MiB, https all the way, through the proxy that `https_proxy` names if it is set, and given up when it brings less than 60 KB in a minute. Bazel
refuses a manifest that has both `crates` and `packages`, so a package that uses `packages` this way is
built here and not by `rattle_binary`; Bazel and these commands do not read each other's files.

**Build.** `build` makes every program (`--bin NAME` one, `--lib` the libraries) in `target/debug`,
or `target/release` with `--release`, which passes `-O3`. It builds for the system that it runs on: there is no
`--target TRIPLE`. A program is one `rattle build --unproved`
of the program and the crates below it, with the standard library already compiled. On Windows a
build without `--release` passes `--baseline`, and `--release` needs the `std\*.rtb` files of the
compiler package: without them it stops before it starts. A release build on Windows is slow, even for
a small program, because `-O3` there compiles the whole standard library again every time: for `hello`
of `cargo rattle new`, preview 2 took 16.8 s against 0.6 s without `--release` (and 0.8 s on Linux),
on an idle 8-core Windows Server 2025 ([measured in #310](https://github.com/rattle-foundation/rattle/issues/310)).
`-O3` also needs 9 GiB of free address space for each of its threads, and stops if there is not room
for one. The output is written under a temporary name and moved into place, so a build that is
stopped leaves no half of a program, and a build that fails leaves the old one. A build whose sources
(every file below each crate's `src/`), compiler, standard library and options are the ones of the last
build is not run again: the second `cargo rattle run` prints no `Compiling`. A file that you save
while a command runs counts for the next one, which builds its crate and those above it. The compiler's own
`--incremental` is a process that keeps running and builds again for each line it reads, and a build
that ends has no use for it. A library is built by the compiler's steps (`interface`, `bodies`,
`object`) into `target/debug/NAME.rti` and its companions. `check` runs `interface`, `bodies` and `lint` only,
into `target/check`: it reads the code and checks its types, which is what a type error needs, and
makes no program. `clean` removes `target` (`--release`: only `target/release`) and says how much; a
`target` that is a link is unlinked and what it points to is left alone. `clean --release` with a link
for `target` or anything above `release` stops and names it. A link inside what `clean` removes is removed
itself, never followed. While a `prove` runs with that `target`, or a `build`, `test` or `check` writes into a folder that `clean` would
remove, `clean` says so and removes nothing.

A folder that a command creates, writes or deletes below `target` goes through one check (`guard`), which
refuses a link, or on Windows a junction, in any part of the path below the project's folder, and names it:
`build`, `check` and `run` (`target`, the profile folder and its `.fingerprint`), `test` (`target/debug/test`,
`target/release/test`, or `test.d` there if a local crate is named `test`), `prove` (`target/prove`, and its `recheck`), the `packages` folder of a download, `bench`
(`target/rattle-bench`) and `fuzz` (`target/rattle-fuzz`). A link is also looked for inside the profile folder: there
it is removed itself, and what it leads to is left alone. These are the person's own choice, so a link there to a
place on this computer is not checked: a folder named with `--target-dir`, or to `vendor`, `new` or `init`, the place where
`pack` writes, and the `install` root. `install` has no target folder.

**Links to another computer.** Windows signs you in at another computer as soon as a program asks what is at a link that
leads there. So on Windows no command looks through such a link: before each question about a path, the links on the way to
it are judged, and a command that comes to one that leads to another computer stops and names it (the search for a compiler
near you passes over it). That holds for a project, and for each place that you name, also by its full path: with
`--manifest-path`, `--compiler`, `--target-dir`, `--index`, `--archives` and the like. To use a folder on another computer,
name it by its own address (`\\nas\work`), and not by a link that leads to it. `clean` removes a `target` that is such a
link, for that asks nothing of where it leads. A link to a place on this computer is used as before, and one that leads
nowhere counts as no file.

Your own links are followed also to another computer: one on the way to the folder that you are in, to this program or its
Python, to a place where it looks for a compiler (`~/.rattle`, `~/Downloads`), or to one that an environment variable names,
and one among your toolchains or in a folder of `PATH`. Any other link of yours is refused like one of a project, as nothing
tells the two apart: also a harmless one, like `../out` in `--target-dir ../out` that leads to your own network drive. A
chain of more than 63 links is refused too, and Windows does not follow it either. Not covered: a link that appears while a
command runs, and what Bazel, Git or another program opens by itself.

**A library as a shared object.** `build --lib --shared` also links each library into `target/debug/libNAME.so`
(`target/release` with `--release`), which a C or Rust program can load, as `rattle_exports` and `rattle_join`
do under Bazel: `imports`, the C compiler with `-shared -fPIC -Wl,-z,nodelete` and `-lc`, then `link --unproved --image`.
It needs a C compiler and Linux. The library marks a `#[global_allocator]` if it uses `std`'s heap. No verdict covers
the file, and the build says so. No contract is checked when other code calls it: as in every build with no proof, the
library's code checks each index, sum, division and shift as it runs, and a check that fails ends the whole process;
with `--unchecked` such a call reads or writes other memory. A pointer that the caller gives is trusted in both. See
[`rattle/examples/from-rust`](../../rattle/examples/from-rust/README.md), which calls one from a Cargo project.

**A program that calls the C library** (an `unsafe extern "C"` block, as `getpid` or `__errno_location`)
cannot be linked by the compiler alone: it needs an image, a program with the C library in it, which the
Bazel rules make with the system's linker. `build`, `run` and `test` do the same steps when `cc`, `gcc` or
`clang` is in `PATH`, and only for such a program: the compiler's own `build` step runs first, and only
its refusal (`needs an --image`, or at `-O3` `calls a function that no object defines`) starts the longer
way, so every other program is built exactly as before. The longer way is `interface`, `bodies` and
`object` for each crate (at `-O3` with `--release`, so a release build is optimized like any other),
`imports`, the C compiler on its output with `-lc`, and `link --unproved --image`. It says `Linking`
with the name of the C compiler and of the function that made it necessary, and the note that nothing
was proved. The C compiler is looked for as the Rattle compiler is: only in the absolute entries of
`PATH`, never in the project's folder. With none, the build stops with a message that says what is
missing and how to install it. Only libc is linked: another C library (`-lsqlite3`) and a C source file
need a place in `Rattle.json`, which is not decided, so a program that needs one stops in the C linker,
and the message says so. `bench`, `fuzz` and doc tests have no such step yet, and Windows has none for
`build` (the message says so).

**Nothing is proved.** `build`, `run` and `check` use no proofs: every build is `--unproved`, no contract
is checked, and after each build the command says so in one line (`-q` keeps that line). The compiler's own
note about that is dropped, so the line is said once. A proved program comes from
[`cargo rattle prove`](#prove-a-package), which writes it to `target/prove/bin/NAME`, or from a Bazel build
(`rattle_binary`, `bazel build`).

A build with no proof is not a build with no checks: each index, sum, division and shift is checked as the program runs, as in Rust's debug build. `--unchecked` leaves those checks out of plain Rattle: an overflow then gives a wrong number, an index past the end reads or writes other memory, and `panic!` and `assert!` print no message. A file in the Rust dialect (`#![dialect(Rust)]`, or a `.rs` file) keeps its checks. No check is added to the standard library's own code.

A program that ends with signal 4 (SIGILL) panicked, and the lines above say why, and mostly where (`std::process::abort` ends it so too, and prints nothing). With signal 5 (SIGTRAP) it ran out of stack or memory. A fault (SIGSEGV, SIGFPE) comes from `--unchecked`, from `unsafe` or foreign code, from a limit on address space (`ulimit -v`) that is too low, or from one of the rarer faults in safe code that only a proof rules out ([threat model](../../rattle/docs/THREAT_MODEL.md)).

**A program with no `main`.** The compiler decides whether a program has a `main`; `cargo-rattle` refuses nothing for it. When `build`,
`run` or `prove` ends with the compiler's own sentence that `main` is missing ("must be defined in the crate's root", or "doesn't export
`main-claim`"), and the program's root file has no `fn main` anywhere in its text, two lines follow it: that the program has no `fn main()`,
and that you add one, or rename the file to `lib.rt` to make a library. A `main` that a macro writes, that `include!` brings or that `use`
imports is the compiler's to judge, and no line is added for it.

**No `src/bin/`.** Cargo makes a program of each file there; here only `crates` says what there is, so `build`,
`check`, `run`, `test` and `prove` warn about a file of `src/bin/` that no crate is made of and say how to list it, and `prove` names it as not proved.

**Exit status and Ctrl+C.** A failed build exits with 101, a refusal before it (no manifest, a bad name,
no compiler) with 1, and `run` with the program's status, after `error: process didn't exit successfully:
...` and a status or signal as Cargo words it (a signal gives 101). Ctrl+C during a build stops the
compiler, removes the half of a program and exits with 130. During a run it reaches the program, which
decides, and the command ends with the program. [Exit statuses](#exit-statuses) has those of every command. No command uses a shell; a path with spaces or letters
outside ASCII is one argument. The compiler splits `NAME=ROOT,DEPENDENCY` at commas, so a crate's root file with a comma in its path
(counted from the project's folder) is refused.

**Features.** A manifest may declare `features` (including `"default"`), mark an entry of
`packages` or `requires` as `"optional": true`, and ask for features of a dependency with
`"features": [...]` and `"default_features": false`. Only the mark in `packages` spares a build that does not use the
package its download. A feature entry lists other features of the
same package, `"dep:PKG"` for an optional dependency, `"PKG/FEAT"` to enable a dependency's
feature (activating it if optional, and then also the feature of this package named `PKG`, where
there is one), or `"PKG?/FEAT"` for a weak dependency feature: it applies only once this package's own
optional dependency PKG is on, not where another package brings PKG into the build (a PKG that this
package needs always has it on). `--features` takes the same two forms. An optional
dependency gets an implicit feature of its own name unless a feature references `"dep:PKG"`. These are
Cargo's rules.
An entry of `packages` is the program's own dependency where its `requires` or the entry's options say so, or
a crate of the program names one of its crates. Any other is there for the package that requires it. While some
entry is left out because it is `"optional"` and off, what `packages` alone brings turns on no feature: the
package that is off was not read (that would download it), and it may be the only one that asks. So an
unused direct dependency without options then gets no default features, unlike in Cargo.
The same holds in a package that another one takes: an entry of its `packages` that its `requires` does not name, that
has no options and whose crates no crate of it names, is there for a package that requires it, and asks for nothing.
`build`, `run`, `check`, `prove` and `test` take `--features` (`-F`, comma or space
separated, repeatable), `--no-default-features` and `--all-features`; `test` in a Bazel module
refuses them because Bazel `rattle_test` targets fix `crate_features` in `BUILD.bazel`. When two
packages ask for different features of a third, the third gets their union, as in Cargo. An
unknown feature is an error that names it. Enabled features are passed to the compiler as
`--feature CRATE/NAME`, and `prove` prints which features its answer is about (since another
feature set is another program). A feature selects optional dependencies and `cfg(feature = "NAME")`
in `.rs` files only: `.rt` files take only `cfg(test)`, and adding `cfg(feature)` to `.rt` files
would change the language and needs an RFC. The index and Bazel take no manifest with `features` yet, and no `requires` with `optional`, `features`
or `default_features`, so `publish` refuses one.

Not yet: other C libraries and C sources for a program that calls foreign code, `fix`, and a cache across crates (each build compiles the crates below the program
again; for a small program that is 0.3 seconds).

**`test_deps`.** Crates for the tests alone, beside those of `deps`, as for Bazel's `NAME.tests`.

- **They see them:** `test` and doc tests; `bench`, which also sees the packages of `deps`; and `prove`, in the proof
  of a crate's tests, for your own package and for one that `-p` names. It proves them first and assumes their foreign
  functions and axioms (your crate's `axioms` has to name theirs), and an edit in one of them asks for a new proof.
- **They don't:** `build`, `run`, `check` and the program itself. `prove` leaves them out where it leaves out the
  tests of another package.

A crate in both lists is taken once, and crates may not lead back to each other through a `test_deps`. A package
that others use lists in `requires` what its `test_deps` names too, so their programs list those packages as well.
`cargo rattle add --dev` adds a package as `add` does and names its crate in `test_deps`.

**What a dependency requires.** `requires` of a package is checked as Bazel checks it: each package has to be in the
program's `packages` at that version or a compatible later one, with the same `from` where both give one, an entry with a
`url` has to give it, and one version of a package serves all that require it. The one difference: `cargo rattle` reads
`features`, `optional` and `default_features` there, which Bazel refuses.

A package with both `src/lib` and `src/main` is two crates, as in Cargo: the library `NAME`, and the program `NAME_main`
above it, which reads the same `src/`. The program's file is `NAME`, as in Cargo: `target/debug/NAME`, and `install`
points `NAME` at it ([GUIDE.md](GUIDE.md) says what each command does with the two crates).

A package is a `.zip` of source files with a manifest, `Rattle.json`, at the
root of its one top folder. Nothing in it runs when it is fetched.

**Examples**, as in Cargo: `examples/NAME.rt` or `examples/NAME/main.rt` is a program that sees the package's
libraries. `cargo rattle run --example NAME` builds and runs it; `build --example NAME` (or `--examples`)
builds it into `target/debug/examples/`. Like every `build`, this proves nothing, and `prove` does not take them.
`test` does not build them.

**Features at `add`**, as in Cargo: `add NAME --features a,b` (`-F`), `--no-default-features` and
`--default-features` write them into the entry of `packages`; features that it has stay. With `--path`, a
feature that the folder's manifest lacks is refused and nothing is written; else the next build names it.

**A word of Cargo's that is not here** is answered with what to type: `info`, `login`, `owner`, `config`,
`generate-lockfile`, `package`, `fix`, `rustc` and `pkgid` name the command that does it, and so do flags such as
`--all`, `--all-targets` or `add --git`. A flag for the test programs goes after `--`: `test -- --nocapture`.

**Before the command**, as in Cargo: `cargo rattle -q build`, `-v`, `--locked`, `--offline`, `--frozen` and
`--color auto|always|never` also stand before the command (`--locked` and its kind are refused where the
command has none). Every command takes `--color`; it colors the status lines. Without it: `CARGO_TERM_COLOR`,
else colors on a terminal and none with `NO_COLOR`.

`cargo rattle -C DIR build` works as if started in DIR, `-V` prints the version and `--list` the commands.

**Completions** of the commands, options and their values, for the command `cargo-rattle` (not for
`cargo rattle`, whose completion is Cargo's): bash `source <(cargo rattle completions bash)`; zsh: write
`cargo rattle completions zsh` to `_cargo-rattle` in a folder of `$fpath`; fish
`cargo rattle completions fish | source`; PowerShell `cargo rattle completions powershell | Out-String |
Invoke-Expression`. The script is made from the commands that your version has; make it again after an update.

## Use an existing Bazel project

From the folder that `//` means in your BUILD files:

```sh
cargo rattle import-bazel --dry-run   # see the manifest first, even if you already have one
cargo rattle import-bazel             # create just Rattle.json
cargo rattle check
cargo rattle watch                    # check again at each save; Ctrl+C stops it
cargo rattle prove                    # with the proof kit; on Windows it proves the Linux program
```

No Bazel install is needed. `import-bazel [PATH]` reads `BUILD.bazel` (or `BUILD`) as text. It runs
nothing in them, fetches nothing and never replaces a file. It follows no link to a folder, and leaves
out what `.bazelignore` names and other Bazel projects below this one. Your Bazel build still works as before.
The package starts at `0.1.0` and takes the folder's name (`--name NAME` to choose another).
The two builds don't read each other's settings. After editing a BUILD file, use `--dry-run` to
compare with your manifest.

For example, a `rattle_binary(name = "draw", deps = ["//geometry", "@rattle//library/std"])`
at the root and a `rattle_library(name = "geometry", deps = ["@rattle//library/std"])` in
`geometry/` give two crates. `draw` depends on `geometry` and `std`. Both rules must be loaded
from `@rattle//bazel:rules.bzl`. Names and dependency lists must be literal. Each folder must have
just one `src/main.rt` or `src/lib.rt` (`.rs` works too). The usual `specs/`, `lemmas/` and
`proofs/` stay where they are. `large`, `threads`, `proof_megabytes` and `const_eval` carry over.

Read the `Skipping` lines. A custom rule, generated sources, a dependency on the compiler or a
setting such as `axioms`, `crate_features` or `proved = False` cannot be translated. The target
and anything that needs it are left out. A separate `rattle_test` harness isn't a crate to import.
If nothing is left, nothing is written. **A proof covers the imported crates, not the targets
left out.** The import does not run a proof or check which version of Rattle Bazel would use.

## Try

`cargo rattle try [FOLDER]` answers "how much of my own Rust project builds with Rattle, and what is in the way?"
It reads `Cargo.toml` (a package, or the members of a workspace), and for each library and program makes a copy
in `target/rattle-try` (`--target-dir` names another place) and runs the compiler's `interface`, `bodies` and
`object` steps on it, in the Rust dialect. Your project is not changed. Nothing is fetched, no `build.rs` and no
macro of another crate runs, Cargo is not run, and nothing is sent anywhere.

Dependencies are built too when their source is already on your disk, for exactly the versions that `Cargo.lock`
names: from the folder of `cargo vendor` (where `.cargo/config.toml` names one in your project, or `--vendor DIR`),
else from the sources that Cargo unpacked (`$CARGO_HOME/registry/src`). `cargo fetch` puts them there. Each is
listed with how it built, and nothing counts as whole when a dependency is not: one with items set aside, one with
a `build.rs`, a crate of proc macros, one whose source is missing. Their functions are not counted as yours. One
version of a crate is built, and under one name: the one that `Cargo.toml` renames it to, or its own.

The compiler reports the errors that it finds in one step, and an error can hide the ones behind it. So when it
refuses an item, the copy loses that item (its text becomes blanks, so every line keeps its number) and the
compiler is asked again, until it builds or the rounds (`--rounds`, 40) or the time (`--time-limit`, 900 seconds)
run out. No trait's default takes the place of what was set aside: a member of a trait's impl goes with the whole
impl, and the type of a `Drop` impl goes with it. An inherent method goes alone, so a method of the same name that
a trait or a `Deref` target gives the type can be called instead. What was set aside is the answer:

- how many files and functions were looked at, and how many functions the compiler made code for. "Builds" means
  that the three steps passed on the copy. It does not mean that the function does what it does in rustc, nothing
  was run or proved, and a generic function is only checked, since its code is made where it is used. Functions
  that `cfg` leaves out (tests, other systems, features that are off) are counted apart. Functions that a macro
  writes are not counted.
- what stops the rest, grouped by cause, the most frequent first, with the number of places and functions, one place
  of each, and what you can do. A place that only fails because something else was set aside is counted under that
  cause as "following from it". The compiler's parser also refuses some items that `cfg` leaves out anyway (a union
  behind a feature that is off). Those are set aside and noted, and no cause counts them, but a build stops there, so
  their file is not among those that build as they are. In a module file of its own behind the same `cfg` such an
  item is not read.
- the files that build as they are, the file that is nearest to building, and a function of numbers and slices
  that is worth a proof first, with the commands. A file of a library or program that the compiler did not get
  through is "not decided", and not among them.
- walls: a `build.rs` (never run: what it writes is missing), a crate of proc macros, and the macros of other crates.
  Rattle has no crates.io, so a dependency is named with where it comes from. A dependency by `path`, and one
  whose source is on your disk, is tried first and used if it builds.

A percentage is never printed: an error in one file can hide the ones behind it, so the counts are what the
rounds gave, and they say so, with the reason, when the rounds did not finish or the compiler crashed ("not decided").
`--features`, `--no-default-features` and `--all-features` choose features as Cargo does, `-p NAME` picks a package
of a workspace (a workspace with more than 60 is tried up to there, and a note says so), and `--json` prints
the whole answer for a tool (`"version": 1`, the set-aside items of each target included). The exit status is 0 when
the report was made. Tests: `tests/test_try.py`, with a stand-in compiler.

## Doctor

`cargo rattle doctor` says what is missing on this machine, one line for each thing, and the one
command or page that mends it. It looks at Python, the system, the compiler (found as `build` finds it,
and started), the standard library, the proof kit (each of its files), free memory, AVX2 (Linux),
a C compiler, AnTT, the toolchain and the home folder. Then it makes a new package in a temporary folder
and builds, runs and proves it, which takes about 15 seconds. A package for Windows without a proof kit leaves
the proof out, and the line says so. It is left out too where the proof kit is missing or
damaged, which has its own line.

The exit status is 0 when there is no error, so a machine that passes can build, run and (with a proof kit) prove
a new package; a warning (no C compiler, little memory) does not stop that. It is 101 otherwise.
`--quick` leaves the trial package out, and does not read the kit again while the sizes and times of its files are
those of the last full check. `--json` prints the same lines [for a tool](#json-for-tools).

## Check and watch

`cargo rattle check` reads the package and checks its names, types and borrows without running it.
It is the quick answer to "is what I just typed right?". Nothing is proved, and its last line says so
and names the command that proves (`note: nothing was proved: ... `cargo rattle prove` proves them.`).
The exit status is 0 when the code checks, 101 when the compiler found errors, and 1 when it could not
run (no compiler, a broken `Rattle.json`).

On a Mac the compiler needs a whole program. `check` builds the selected programs in `target/check`.
For libraries that none of those programs use, including a package with only libraries, it builds a
temporary program with an empty `main` and removes it after the check. It never runs that program.
Use `check --lib` for the libraries alone or `check --bin NAME` for one program and its dependencies.
The Mac compiler still cannot build a library on its own or prove the result. In a package that has programs
too, `build` makes the programs and checks the libraries that none of them use.

When the code checks, it also shows the warnings of `rattle lint` for the crates of the package and of each
package that it takes from a folder of yours: an unused variable, import, `mut`, item or result
([the list](../../rattle/docs/REFERENCE.md#warnings)). A downloaded package gets none. A crate that did not
change shows its warnings again, and `-q` hides them. They do not change the exit status, unless a
`#[deny(..)]` makes one an error. `--warnings allow` does not look for them at all, so such an attribute then says
nothing, and `--warnings deny` fails with status 101 if there is one, or if the step that looks for them could not
run, for a CI job. `watch` takes the same option.

`cargo rattle watch` keeps running and checks again each time that you save a file of the package, of a
package that it takes from a folder of yours, or `Rattle.json`. It looks at the files ten times a second
(a few `stat` calls, nothing to install; about 0.3 % of one processor while idle, and on Windows
also one short open of each file, for the time of its last change), waits until a save is
over, and runs the same check in its own process, so no interpreter starts. A crate that your edit does
not reach is not checked again. On a Mac, `watch` rebuilds any temporary program each time it checks. One screen
shows the answers, and the three are never mixed up:

```text
cargo rattle watch  hello v0.1.0    14:02:11    Ctrl+C stops
check  1 error  0.08 s

error: expected `u8`, found `bool`
  --> src/main.rt:9:17
   |
9  |     let n: u8 = true;
   |                 ^^^^
proof  not looked at: the code does not check
```

```text
check  ok  0.07 s  not a proof  (names, types and borrows are fine)
proof  NOT PROVED  changed since the proof: hello::double
```

- `check` is what the compiler found without making code. `ok` there is not a proof.
- `proof` says whether the files are still those that `cargo rattle prove` proved (`PROVED`), or
  `NOT PROVED`, with the functions that state a contract and changed since the last proof (found by
  their lines, so a neighbor's comment may name one too), or the reason that `status` gives. `--prove`
  runs `cargo rattle prove` beside the watch after 3 seconds without a save, and a save stops it. On
  Windows the line names the target, because the proof is not about the `.exe`. A library alone gets no verdict: its line stays `NOT PROVED`, and says
  so when the proof found nothing open.
- `--run` builds and runs the program after a check without errors (stopped after 10 seconds or by the
  next save); `--test` runs `cargo rattle test`, also when you save a source in `tests/`. Each shows its
  own line (`run`, `test`) and the last lines of its output.

The first 3 errors are shown, `--errors N` changes that, and the rest is counted. The screen is never
higher or wider than the window: fewer errors are shown in a low window (the first is always there), a
long line of code is cut around the mark that points at the error, and the `check` and `proof` lines
stay whole down to 40 columns. One `watch` runs for a package at a time: a second one says so and stops
(`--target-dir` gives it a folder of its own). A broken file, a
renamed or deleted file, an editor that saves by renaming, two saves in a row and a new dependency in
`Rattle.json` all give the answer for the files as they are when you stop. Ctrl+C, `kill` or closing the terminal
ends it and everything it started. Without a terminal, or with `TERM=dumb` or `NO_COLOR`, there are no colors, and
nothing is cleared: each answer is printed below the last. `--color always|never` decides it.

`--message-format json` (on `check` and on `watch`) prints one JSON object per line on standard output,
as `prove` does, with `version` 1 and `reason`: `error` (an error or warning, as in
[PROVE-JSON.md](PROVE-JSON.md): `file`, `line`, `column`, `message`, `code`, `rendered`; a warning's `code` is the
name of its lint, such as `unused_variables`),
`check-finished` (`verdict`: `checks`, `refused`, or `failed` when there is no answer about the code: `check` could
not run, status 1, or the compiler crashed or failed with no error in the code, 101; `message` says why and is
otherwise `null`; a limit of the compiler, such as how deeply macros nest, is `refused` here and `failed` in `prove`;
`"proved": false` always; `errors`, `warnings`, `seconds`, `exit_status`), and for `watch` also `proof-state`, `run-finished` and
`test-finished` (`exit_status`, `timed_out`, `seconds`, and `output`, the last lines that it printed) and
`watch-stopped` (`cycles`, and `exit_status` and `message` as in `check-finished`: 0 and `null` if you stopped it, 1 and why
if it could not start). Each line of a `watch` has the `cycle` it belongs to. A
reader skips a `reason` that it does not know. Everything else, such as the warning about a key of
`Rattle.json` that nothing reads, goes to standard error. `proof-state` comes only in a cycle whose check found no error. It has a
`state`, and with it:

| `state` | Also |
|---|---|
| `looking`, `proving` | |
| `proved` | `functions` (how many), `up_to` (how many of them rest on contracts of foreign functions), `assumed` and `assumed_may_lack` as in [the last line of `prove`](PROVE-JSON.md), and `seconds` after a proof that `watch` ran |
| `refused` | of the last line of `prove`: `verdict`, how many `goals` and `errors` came before it, and `why`, its `message`. If `prove` was ended before that line: `failed`, and `why` says by what |
| `never`, `stale` | `why`, `changed` (the functions that changed since the proof) and `unproved` (how many state a contract that no proof covers) |
| `unknown` | `why` |

## Print the contracts

`cargo rattle contracts` prints each function of the package with its header and its clauses, as the compiler
reads them: after macros and names, and with the clauses of the trait's method for a method of a trait's `impl`.
It needs no proof kit, and it says what a contract is, not that it is proved (`status` says that). It runs the
compiler's `interface` step for each crate below and `contract-list` for each crate of the package, so a
mistake in a body does not stop it, unless the body is one that other crates need.

`--message-format json` prints one JSON object per line for a tool, a line for each function and each type of a
signature, and a last `contracts-finished`: [the format](../../rattle/docs/CONTRACTS-JSON.md). `--tests` adds
what only the test build has, and `--all` the crates of dependencies. The clauses of the standard library's
traits come from `std/contracts.jsonl` of the compiler package. A package without that file leaves them out, and
each line that lacks some says `"clauses_complete": false`. The exit status is 0, 101 when the compiler refuses
the package, and 1 when it could not run.

## Pages of a package

`cargo rattle doc` (or `cargo rattle d`) writes `target/doc/`, one page for each crate and a list of them in
`index.html` (the page of a crate called `index` is `index-crate.html`). At the root of a workspace all members'
pages go into one `target/doc` there. The page of a crate that is gone is removed (only a page that `doc` wrote,
and none in a folder that `--target-dir` names, and none while a member of a workspace lists no `crates`).

A page has the crate's own words, then a list of what there is by module, types before functions, then each item:
what its `///`, `//!` or `/** */` comments say, its signature and its contract. A method stands under its type.
What a trait of yours does for types of others is one line, `Implemented for ..`. A library's page has what a
caller can name, with what `pub use` re-exports shown where it is re-exported; a program's page has everything.
``[`name`]`` and `[words](crate::name)` in a comment link to that item, and a web address is written out beside its
words. A contract is called proved only as `status` says it at that moment: after a change, run `prove` and
`doc` again.

The pages are plain HTML files with no script, and they need no network. `--open` opens the first one in your
browser. It needs the compiler, but no proof kit. A source that changes while the pages are written stops the
command. Not there yet: a search and pages for dependencies.

## Edit a handwritten proof

With a Linux compiler package that includes `--antt-lsp` and the proof kit, set the language server for
`proofs/*.antt` to `cargo rattle antt-lsp` (stdio), starting in the package directory. For several crates
pass `--crate NAME`. Use the matching compiler package, not a standalone AnTT installation.

The editor never downloads a dependency. For a package with a URL, run `cargo rattle build` once
and pass the same `--target-dir` to both commands if you use one. The editor checks the archive
in `target/packages/` against the manifest's SHA-256 and unpacks a private copy. It doesn't use or
replace the build's unpacked sources.

Try [operations](../../rattle/tests/programs/operations). Copy `src/` and `proofs/` into a fresh directory
and put this `Rattle.json` beside them:

```json
{"name":"operations","version":"0.1.0","crates":{"operations":{"path":".","deps":["std"]}}}
```

Open `proofs/Lib.antt`. Hover over `goals.main`, `main-contract` or `src.main`: the compiler supplies
the modules, not `antt-project.json`. Change `result ≡ 7` to `result ≡ 8` in `src/main.rt` and save.
The unchanged proof now fails. Undo and save again to clear the error.

The edited proof is checked as you type. Its imports come from saved files. Saving a source, spec or
proof replaces the compiler worker and reopens the buffers, including unsaved text. The editor skips
Emacs lock and autosave files, Vim swaps and `~` backups. `prove` still checks the folder strictly.

Generation has 90 seconds by default, including interfaces and contracts of dependencies.
For a large crate try `cargo rattle antt-lsp --startup-timeout 300`. On timeout or a lost
worker the editor reports the problem and retries once. A later failure gets its own retry
once the replacement has reopened the proofs. If it keeps crashing on the same buffer,
save a proof to try again. A failed generation never answers from the old program.

A generated definition need not have a file to jump to. The server is for the ordinary crate,
not `ForTests` or separate `Impls` files.
It writes no theorem or proof record. Run `cargo rattle prove` for a verdict.

## Prove a package

`build` and `run` prove nothing. `cargo rattle prove` does: it checks the contracts and proofs of the package
and of the crates it needs, and says `Proved` or what it could not show ([what it leaves out of another package](#proofs-of-another-package-that-are-not-checked) it names beside `Proved`). It needs no Bazel and no checkout of Rattle's repository, only a
compiler package that has a `prove/` folder, the proof kit (a package without one cannot prove, and says so).

```console
$ cd sift
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving sift v0.1.0 (.)
      Proved `sift` (5 steps, 3.5s) for x86_64-linux
...
note: this proof is for no features (another feature set is another program).
note: this rests on this compiler's own checker, which is not itself verified, and on the logic and the standard library's proofs, which are taken from the proof kit, which was checked when it was made. It says that the code meets its contracts (`requires`, `ensures`, and specs/ if there is one), and nothing about whether they say enough: read them.
...
note: this proved a library alone. Some checks run only on a whole program, so rely on a library's contracts through a program that is proved.
```

**On Windows** `prove` checks the same thing: the program for `x86_64-linux`. Nothing models Windows, so no proof covers a
`.exe`, also not the one that `build` makes of the same package, and each `Proved` says so. A file `NAME.windows.rt` is no module of
the proof. The compiler package has to be one for Windows with a `prove/` folder,
which comes from the separate download `rattle-x86_64-windows-prove.zip`. `prove` asks the compiler
by which name it read each source file, and refuses if Linux finds nothing by that name: `mod geo;` where the file is `Geo.rt`, or an
`include_str!` whose path has a `\`. So it does for `Rattle.json`, for the folders of a crate, and for the `path` of a package,
unless that is a whole path, as `C:/dep`. (In a symbolic link a `\` is taken as `/`, because git writes it so on Windows.) An `include_str!` in a comment
counts too, because the compiler reads its file. One file is not compared: that of a `mod` which a macro writes, if the file's own
`#![cfg]` leaves it out. `prove` reads the whole proof kit each time, which takes a second or two.

`prove` refuses a crate of your own whose root says it is for another system (`#![targets(..)]` without `x86_64-linux`, or a
`#![cfg(..)]` that is false for `x86_64-linux`); a `cfg` that hangs on a feature or on a name that `prove` does not know is left
to the compiler. Such a crate of another package is proved as the compiler reads it, and a note says that `Proved` says nothing of it.

`prove` runs no tests, and a `#[test]` that fails need not stop a proof, since a proof speaks of the stated
contracts; run `cargo rattle test`. (A `#[total]` test in `src/` is proved not to panic; one in `tests/` is not.) Where the package has tests, `prove` says how many `#[test]` functions it did not
run (`tests_not_run` in the last line of `--message-format json`). It cannot count the tests that a macro makes, so
where a macro call could make one, it says that there may be more (`tests_not_run_may_be_more`).

Of another package that yours needs, nothing under `cfg(test)` is proved: where `prove` sees that it has
`#[test]` functions, or may have, it names the package in
a note (`tests_not_proved` in the JSON). `cargo rattle prove -p NAME` proves the tests of the package NAME too, one that the proof needs.
All its other code is proved as before.

**Memory and disk.** `build` and `test` need under 100 MB of memory and a few MB of disk for a small package. `prove` needs more: about 1.2 GiB of free memory for a new program, about 1.4 GiB for one that uses a library such as `json`, and up to 3 GiB for a large package and about 6 GiB for one that serves with `server`, so use a machine with 8 GB or more. On disk, the compiler package with its proof kit takes 3.4 GB, and a proof keeps up to a few hundred MB in `target/` and in `~/.cache`.

A package that `cargo rattle new` made proves as it is. If a proof stops because the package has no default
tactic (a `proofs/Lib.antt` with `pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic`), or because
a function that prints is not marked `#[unconfined]` (as a package from an older `new` has it), `prove` adds one
`help:` line that says what to add. It does the same for a `specs.NAME` that `specs/` does not define. When a step
says no, the last line says to change the code, the contract or `proofs/`, and to run `prove` again. None of these
lines is printed with `--message-format json`. A program that starts another program (`std::process::Command`) is
refused by `prove`, and below the compiler's own lines `prove` adds that `run` and `build` work for it.

A crate has `src/`, and beside it `specs/` (what the contracts say), `proofs/` (loop invariants and lemmas) and
`lemmas/`, as in a Bazel crate: the `rattle` skill's "A whole crate" shows one. A body that breaks its contract, a loop invariant that
is too weak and a hole (`?goal`) are each refused, with the compiler's own message, and the exit status is 101:

```console
$ cargo rattle prove
    Checking the proof kit of /home/you/rattle-x86_64-linux
     Proving sift v0.1.0 (.)
...
error: `small` has goals that its tactic doesn't prove
...
error: the proof of `sift` with its tests failed, so nothing is proved
help: change the code, its contract or proofs/, then run `cargo rattle prove` again
```

What `prove` does, in order, for each crate (the crates it needs come first): the interface, the theorem of the
crate's tests, its contracts, its theorem and its typing. A program (`src/main.rt`) gets its theorem and then a
verdict over the whole program, and `target/prove/bin/NAME` is the proved executable. These are the steps and
the arguments of `rattle/bazel/proofs.bzl` for the proofs, and the same crates give the same yes or no under `bazel build`.
It is the proofs only: `prove` makes no object code for a library, so a crate can still fail to build after a yes.
Before the first step, the sources of `src/`, each other file there whose name a source has in a string (as in
`include_str!("notice.txt")`), and the `.antt` files of `specs/`, `lemmas/` and `proofs/` are copied into
`target/prove/in/`, and the steps read the copies: a file that you save while it runs, a file
outside those folders and a link in them change nothing, as in Bazel's sandbox, and a link or a folder that is a link is
refused. A step runs with the environment that Bazel gives it (nothing of yours), and one command at a time in a target folder.
On Windows it also gets a folder for temporary files, which `prove` makes in yours (`TMPDIR`, or else `TEMP`) and removes at
the end. There the proof of a program keeps its tables. They need a disk of this computer that has sparse files, as NTFS
has, with 8.6 GB free, and a path of at most 187 characters. Otherwise they can take 8 GB of memory for each thread, up to 64 GB: `prove` says so before it starts,
and `doctor` warns of it.
A crate named like one of the standard library, with a `src/lib.rt` and a `src/lib.rs`, with a dependency named twice or with
a setting of the wrong type is refused, as Bazel refuses it.

**What a "yes" rests on.** The compiler's own checker, which is not itself verified; the logic and the standard
library's proofs; and the files of the kit. The kit's results were made by Bazel's steps when the package was made,
and `prove` checks each of the kit's files against the size and sha256 in its `KIT.json` before it starts. Once they
have passed, a later run compares only what the file system says of them ([the limits](PROVE-PACKAGE.md)); `--check-kit` reads them all again. A file
that is missing, changed or added is an error, never a yes. That says the files are whole, and not who made them:
compare the archive's own `SHA256SUMS` with the release page. To trust none of the kit's prebuilt results, run
`cargo rattle prove --recheck`: it checks the logic and the standard library again from their texts, which the kit
holds, and then your crate. Its steps come from the kit too: a recipe that leaves a result of the library out,
copies one, reads one that no earlier step made, or gives a step other options or texts than the rules give the steps
of its crate is refused before the first step. The texts themselves are not compared with any known hash.
That takes minutes (about 4 on 16 cores, and about 10 GB of disk in `target/`). One of its steps needs much
memory (up to 12.8 GB committed on Windows): with less than 13 GB free there, or 10 GB on Linux, `--recheck` says
so before its first step and goes on, and the computer may become slow or a step may end for lack of memory. It
starts nothing only where a fixed page file, or memory and swap, or a container's limit can't give that much.
A step that fails, or ends with no output, stops the proof; `Proved` is printed only after every step has run.
`--check-kit` only checks the kit's files.

**Loop invariants that you don't write.** `cargo rattle prove --fill` helps where a proof stops at a loop and
`proofs/` is still one `Lib.antt` with the line that `new` writes (with any other line, a comment too, it writes
nothing). It runs `prove` on copies of the package with guessed invariants (what the loop has left of its list, the
contract's clauses said of the items behind it, counters and their bounds), keeps the guesses that hold at entry and
after a turn, and writes `proofs/Invariants.antt` and `proofs/Lib.antt` if together they prove the package. Then it
proves once more, as usual, and only that run says "Proved"; if it does not, `proofs/` is put back. A guess is
checked like text that you wrote, so a wrong one is refused; your code and contracts are not touched. It takes a few
to a few dozen extra runs, gives up after 300 seconds (`--fill-seconds`), finds nothing for many loops, and does
nothing for a package that is proved as it is. It needs `fill.py` beside `cargo-rattle`, it copies no package that
holds a link, and it does not go with `--message-format json`.

**Invariants to paste.** For a few plain loops, `prove` without `--fill` prints the whole text of the invariant, with
its `from .. use` lines and, where the default tactic does not know enough, `proofs/Lib.antt`: a list built from a
slice by `push` (a map, a filter), a total added up with `checked_add` that the contract calls the `sum` of the slice
(`Rattle.alloc.specs.Lemmas.Totals`), a count of some items, the largest or smallest item or its place, a square root
found by counting up, a search of a slice from either end, two slices compared item by item, items written anew from
numbers (`items[i] = 2 * items[i]`), the numbers of a range or one value pushed again and again, and a slice copied
from its end; a `for` over a `&mut` slice that writes each item from itself, where the `ensures` says what the slice
becomes (`specs.NAME items.old`, or `replicate (length items.old) value`); a sum or a product over `1..=n` or `0..n`
that a function in `specs/` also computes step by step, under a `requires` that bounds `n` by at most 64 (with the
proof that it cannot overflow); and Euclid's loop, where the `ensures` says that the result divides the two arguments
or is not 0. It is a proposal that `prove` checks like your own text. Where the `ensures` speak of how much there is and
not of what a list holds, `prove` also prints the record that lets a plain loop run: the measure and the bound of a
`while` that counts to its end (or takes one number from another), a count of some items, the last place that fits,
and the number of elements pushed. A loop of another shape gets none, but for the iterators below.

**Iterators.** Where an index into a piece of `windows(N)`, `chunks_exact(N)` or `chunks(N)` is open, `prove` prints
the invariant with the length of a piece; for `chunks(N)` only where the list is known to have a multiple of `N` items
(an array of a written length, or a `requires`), since the last piece may be short. It also prints one for two lists of
equal length walked with `zip` into a `Vec`, for `.iter().rev()` into a `Vec`, for an index from `(0..xs.len()).rev()`,
and for a loop that takes pieces off a slice with `split_at` and counts them. For `enumerate`, where the number is
kept, and for an index from `step_by`, it says what to write instead: the default tactic does not follow them. These
close the goals on indexing and counting; what a contract says of the items is for your invariant to say.

For two shapes the default tactic does not find every goal, and `prove` prints `proofs/Lib.antt` with the answers
too: a loop that returns `true` at the first item that fits, where the contract says there is such an item or none,
and a comparison of a slice, or of the bytes of a string, with itself from both ends.

If AnTT reaches its step limit, use `cargo rattle prove --step-limit COUNT` to change the budget for
each proof task. `COUNT` is a positive integer less than 2^64. Without the option, each task has
50 million steps. A proof that stops at a limit ends with status 3, not 101. The budget also applies to proof steps rerun by `--recheck`. `--check-kit` does not
take this option.

To reproduce the mixed-arithmetic proof benchmark, run this from the repository root on Linux
with `cargo-rattle` and its matching compiler package with a proof kit. The generator creates a
new package with 3,000 functions. CI's `many_functions_test` uses the same source and tactic
with Bazel-built standard-library inputs and a ten-minute test limit.

```sh
kit=/absolute/path/to/compiler-package
work=$(mktemp -d)
python3 rattle/tests/prover/many_functions_package.py "$work/manyfunctions"
(cd "$work/manyfunctions" && cargo rattle prove --compiler "$kit" \
  --offline --lib -j 2 --step-limit 50000000)
```

`prove` keeps what AnTT checked, sealed, in your own folder (`proof-cache`, beside the records that `status` reads), so that a run
after a small edit checks again only what the edit reaches. [PROVE-PACKAGE.md](PROVE-PACKAGE.md) says what is kept and when it is
not used. `--no-cache` starts every step from nothing, which is the way to make a verdict that others rely on, `--recheck` uses
none, and `clean` removes it. Whoever can write to your cache folder can change what it says (AnTT believes it, as it believes any of its own files), so never use a cache that somebody else made or a shared one, and make a verdict that others rely on with `--no-cache`, which proves from nothing. To leave out the steps of libraries that a run of yours has proved before, in this project or another, see `--keep-proved` and `--proved` in [PROVE-PACKAGE.md](PROVE-PACKAGE.md#taking-whole-libraries-from-an-earlier-run).

`--message-format json` prints the open goals as data for an editor or a script: one JSON object per line on standard
output, with each goal's place, facts and the text to paste. [PROVE-JSON.md](PROVE-JSON.md) says what each line holds.

**The values of a goal that does not follow.** When a tactic says that a goal does not follow, the compiler looks for
values at which everything known holds and the goal fails, and has the prover's kernel check them. It says them in your
names, under the goal: `all that is known holds, and the goal fails, at v = [7, 9], result = 9`. `balance.old` and `x.new`
are a `&mut` before and after, `now.i` is a loop's state, and `result` is what the function returns. If a
parameter `now` has a field `i` too, both are said with their paths, as `args.now.i` and `loop-i.i`. A list, an `Option`, a
float, a struct and an enum are written as in your code. `usize::BITS = 32` says that the goal fails on a 32-bit
target, which counts unless the crate's `#![targets]` leaves it out. Where it finds none, `grind_qf` and `omega` may still print
numbers of their own, as terms of the prover (`known.args.a` = `2147483648`), and `prove` puts your names on them. It
says either in one line under the place of the function:

```text
values at this goal: in `midpoint` (src/lib.rt:10), "`+` stays in range" does not follow. a = 2147483648, b = 2147483648 fit everything that is known here, and the claim `(a + b) < (2 ^ 32)` is false for them ((2147483648 + 2147483648) < (2 ^ 32)). Either the code is wrong there, or an invariant or a `requires` is missing.
```

Such values are a hint that something is missing, and not always a run of your program: a weak loop invariant gives
values that the program never reaches. So that line never says "counterexample". `prove` never starts a function of
your package by itself, because a package that you only downloaded to check it is not code that you chose to run. With
`--run-values` it runs the function on those numbers, where it can: a plain `pub fn` at the top of a library crate, with
whole numbers, bools and `&mut` of them as parameters, a number for each, a `requires` that computes true on them, and a
goal of an `ensures`. Use it on a package that you wrote or have read: the function can do anything that your user can
(it gets a group of processes of its own that ends when the ten seconds are up, and limits on memory, on what it writes
and on processor time, where the system has them, but no more. On Windows `prove` sets none on processor time, and
Windows has none on what it writes to files of its own. What it prints is limited there too, but not to the byte: `prove`
looks at the size while the program runs, and stops it over 1 MiB). `prove --run-values` builds a small program with
`rattle build --unproved`, calls the function on the numbers, and says what came back:

```text
broken by: `clamp` (src/lib.rt:9), the `ensures`: I ran clamp(0, 1, 2): it returns 2, and the contract asks for 1.
```

What speaks there is the run, not the prover's numbers. A build without proofs checks each index, sum, division and shift
as it runs, so on numbers that make a sum overflow the line says that the function panics. If the clause holds for the run, the line says that the numbers
are no run of the program and that the facts lack something that the code never does. On Windows it runs the program for Windows and says so: the
proof is about the one for Linux, which can do something else, as where a module has a `NAME.windows.rt`. If `prove` cannot compute the
clause (a list, a signed number, a function of your crate), it says so and shows nothing as false. A run is made at most
four times in one `prove`, and a build that fails leaves the first kind of line. A goal
for which nothing finds values gets no line. `--no-values` prints the compiler's text as it was, and leaves `broken_by`
null in the JSON ([PROVE-JSON.md](PROVE-JSON.md)).

**What a yes says, and what it does not.** It says that every contract in `specs/` holds for the code (and for a program, that it has no
undefined behavior). It says nothing about whether the contracts say enough (`ensures { ⊤ }` is proved by anything),
so read `specs/`. A library alone is proved on its own: some checks run only on a whole program, so rely on a library's
contracts through a program that is proved. `prove` says so, and names the library, whenever no program that it proved uses
one (also when the package has another program), and `-q` does not hide it.

**What is not supported yet.** A crate that sets `unproved`, `sliced` or `unproved_tests` in
`Rattle.json` is refused, since such a crate's yes would need more words than `prove` has.
(`const_eval` is accepted, as a boolean: `prove` gives every crate the codegen interfaces of its dependencies, which
is what a constant of a type from another crate needs.)

**`"axioms"` in Rattle.json.** A crate may accept the logic's axioms by listing them:
```json
{"axioms": ["Prim.Axiom.lem"]}
```
The logic has two: `Prim.Axiom.lem` (excluded middle) and `Prim.Axiom.ac` (choice).
Each must be a list of names the logic knows, with no duplicates. If crate C depends on crate D that
lists an axiom, C must also list it (as Bazel's `proofs.bzl` requires). `prove` passes each axiom as
`--axiom NAME` to the compiler steps and copies any `NAME.verdict.axioms` sidecar beside the proved
program. A listed axiom counts as accepted even if no proof in the crate uses it: a verdict that
accepted an axiom is `proved-up-to` in `status`, never plain `proved`, and the `prove-finished` JSON
line has `"axioms"` whenever any were listed.
Programs that call foreign code, and Windows (nothing models it), are refused too. A crate of the library other
than `core`, `os`, `access`, `global`, `alloc`, `heap` and `std` is not in the kit.

### Proofs of another package that are not checked

A package may keep in `specs/`, `lemmas/` and `proofs/` the proofs of a crate that its `Rattle.json` does not list,
as `http`, `crypto` and `json` of the stack do for crates that only Bazel builds. In a program that uses such a
package, `prove` leaves out each file that names a crate which the program does not have (`Rattle.scan.…`), and the
`mod` line of that file. It says so on the `Proved` line, in a note below it, in `status`, in `watch`, and in JSON as
`contracts_not_checked`: of that package's code `Proved` then says only that it has no undefined behavior. A contract
in the sources that needs a spec of such a file makes the proof fail; no clause is dropped. Every other file is
checked as ever, and in your own package a name of a crate that is not there is an error.

A package that is to have its contracts checked here lists every crate that its proofs name in `crates`, each with
its own `specs/` and `proofs/`.

A package that cannot be proved at all stops the proof, and `prove` names it. `check`, `build`, `run` and `test` still work.

## How much a contract says

`cargo rattle strength` answers, for each `pub fn`, whether its contract fixes the result. A proof says that the code
keeps its contract; a contract that says too little is kept by wrong code too (a `max` that promises only "at least `a`
and `b`" may return 4294967295).

```sh
cargo rattle strength                          # all your crates
cargo rattle strength --function max --each    # one function, with its time
cargo rattle strength --function max --examples
```

| Answer | Means |
|---|---|
| `fixed` | Proved: the contract allows one outcome (result and `&mut` values) for each input. It doesn't say that it is the right one |
| `loose` | Two outcomes keep the contract for the same input. The compiler checked both, and that the input meets every `requires` |
| `open` | Neither was shown, the compiler crashed or met a limit at this function, or the command can't handle it yet. The reason is printed |

It works in a copy of the package in a temporary folder, so your package is not written to. It needs the compiler
package with its proof kit, and it does not prove your code: run `prove` for that.

**How.** To each copy it adds a function that calls yours twice with equal inputs and has to prove that both outcomes
are equal. A caller knows nothing of a call but the callee's contract, so this is proved only if the contract fixes the
outcome. For `loose`, a caller with literal inputs has to be proved (they meet `requires`), and so have two twins of
your function: the same contract, those inputs, and a body that returns a value of its own. A failed proof alone is
never `loose`. Every run also plants a function with a lax contract, and if that were accepted, the run stops.
A `fixed` or a `loose` counts only once a trial proof of just its helpers succeeds, and once the same helpers with
`False` to prove are refused. The compiler prints only the first 100 errors; when it leaves some out, the command asks
again in smaller portions.

When trying concrete inputs and outcomes, `strength` tries small integers and numbers from the function's
own clauses. For instance, `requires { status ≡ Some 73 }` suggests trying `Some(73)` even if another
function lists a dozen other numbers first. The search is bounded; finding no such input isn't a proof
that the preconditions are impossible.

**Examples.** For an integer result, `--examples` looks for up to three allowed answers and one that the
contract rules out, all on the same input. For example, `x ≤ result` and `result ≤ 7` allow 5, 6 and 7 at
`x = 5`. To rule out 0, a caller has to **prove** that the result cannot be 0. Failing to prove that 0 is
allowed wouldn't show that.
The postconditions might even be impossible on this particular input. The command only shows a
ruled-out answer alongside an allowed one.

This search needs extra proof runs. It tries a few numbers, not the whole type. It handles integer and
boolean arguments by value or shared reference, without `spec` or `always` clauses. It doesn't run the function.
With `--message-format json`, `examples` gives `inputs`, `allowed` and `excluded` (`null` if none was
proved excluded). `examples` itself is `null` for an open verdict or an unsupported signature.

**Loose on purpose.** Say so above the function, with a reason that the output shows:

```rust
// strength: loose: the caller only needs a bound
pub fn halve(a: u32) -> u32
    ensures { result ≤ a }
```

`--deny-loose` ends with status 101 if a function is loose with no such line, or if the compiler stopped before it answered on one.

`--message-format json` prints one JSON object per line, each with a `reason` and with `version` 1. A `function` has
`crate`, `function`, `place`, `verdict` (the answer above), `why`, `witness` (the two outcomes: `inputs`, `first`,
`second`), `on_purpose` (your reason, or `null`), `total` (whether it is `#[total]`) and `seconds` (with `--each`). The
last line is `strength-finished`: how many are `fixed`, `loose` (`on_purpose` of them with a reason) and `open`, how many
methods were `not_looked_at`, `seconds`, `exit_status`, and `message`, which says why there is no answer or is `null`.

An input can be a `Result`, too. If only `Err(1)` meets `requires`, both proposed outcomes must keep the
contract on `Err(1)`, not just on some error. This needs a payload the command can write in a clause.

For `&mut [T]`, a witness can change the elements, not the length. For instance, a contract that promises only
`length items.new ≡ length items.old` can allow both `[0]` and `[1]` for the same input `[0]`. If the only legal
input is `[]`, there is no such pair.

**Inputs of a type with private fields** are made by calling its public constructors (`#[total]`, with an `ensures`),
as a program would. What the constructor's `ensures` says of the value is taken at its word: `prove` checks it.
If a proposed outcome uses a constructor, `strength` also asks the compiler to prove that the two outcomes differ.
For example, `Id::new(0)` and `Id::new(1)` may both give the same ID. If no pair can be told apart, the answer
stays `open`.

**Time.** A contract over a heavy spec (a cipher, say) can make one crate take minutes.

**Not handled yet** (each comes out `open` or is not listed):

- methods of traits and trait impls (not listed), `unsafe`, `async`, `#[unconfined]`, `impl`/`dyn` parameters, `&mut` and `Ghost` results;
- a counterexample for floats, strings, `char`, `HashMap`, enum variants with data, generic structs, or a `spec` or `always` clause;
- a counterexample that needs an input with private fields written field by field, where no public constructor makes
  the value: it is printed, and the function stays `open`, since no program may be able to make that value;
- a function is `open`, with the reason, if what comes out has an `impl Model`, or if it takes a nested `&mut`, a raw
  pointer, a `Cell`, an `FnMut` or another value that a call may change unseen, or has `always`, `requires*`,
  `ensures*`, a ghost parameter or a clause about IO;
- what a function does to statics or through a type of another package that changes behind `&` is not seen: an outcome
  is the result and what is left in `&mut` arguments, as clauses see them;
- a function that isn't `#[total]` is marked: its contract says nothing of a run that panics or doesn't end.

The same question is asked by [Couplet](https://github.com/notrabbits/rattle-couplet) (Apache 2.0) and, for Dafny, by
[DafnyCert](https://arxiv.org/abs/2611.15548). `stack/proof_controls.py` asks the other half: it changes the code and
sees whether the proof notices.

## Exit statuses

| Status | Means |
|---|---|
| 0 | Done. For `prove`: everything that you asked for is proved. For `watch`: you stopped it |
| 1 | It could not start, or refused before the work: no compiler, a broken `Rattle.json`, no proof kit, an archive that breaks a rule. Also a file that `fmt` cannot format or, with `--check`, would change, and a step of `prove` or `strength` that ran for more than an hour |
| 2 | A wrong command line |
| 101 | The answer is no: the code does not compile, a contract is not proved, a test, a benchmark or a fuzzed program failed, `doctor` found an error, `strength --deny-loose` found a loose contract or got no answer on a function. All commands but `prove` and `try` also give it for a crash of the compiler (`strength` goes on after one at a single function), and `prove` for a step that fails and names no error of your code, as on a full disk; the message says so |
| 3, 4, 102 | Of `prove`, and no answer about your code: a step met a limit of the compiler (3), a file changed while the proof ran (4), or the compiler crashed (102) |
| 130 | Ctrl+C |
| 141 | Whoever read its output closed it before the end, as in `cargo rattle status \| head -3`. It stopped there, or its last lines were not read |
| any other | Of `run`: the status of your program. One that a signal ended gives 101, and a panic ends a program that Rattle built with a signal |

With `--message-format json` the last line of `check`, `contracts`, `prove`, `strength` and `watch` has the same number as
`exit_status`.

## JSON for tools

| Command | What it prints on standard output |
|---|---|
| [`check`, `watch`](#check-and-watch), [`contracts`](../../rattle/docs/CONTRACTS-JSON.md), [`prove`](PROVE-JSON.md) and [`strength`](#how-much-a-contract-says) with `--message-format json` | One object per line, each with a `reason`. The last says how it ended (`check-finished`, `watch-stopped`, ...); without it the output was cut off, or the command line was wrong (status 2) |
| `build --message-format json` | A line for each program (`compiler-artifact`, with `target` and `executable`) and a last `build-finished` with `success`; the compiler's messages stay on stderr |
| `locate-project` | One object: `root`, the path of `Rattle.json` |
| [`metadata`](#metadata) | One object |
| `status --json` | One object: `package` (`name`, `version`), `proof_target` (what a proof is for), `summary` (how many functions there are for each [word](#status), and how many `tests`), `crates`, `assumptions` (each foreign function: `kind`, always `foreign`, its `crate`, `name`, `file`, `line` and `abi`), `assumptions_found_by` (`source scan`), `assumptions_may_lack` (how many macros and unread files may declare more) and `rests_on` (what every proof rests on, in words), and `reused_steps` if the last proof took steps from an earlier one. A crate has its `name`, `package`, `kind` (`bin` or `lib`), `state`, `why`, how many `files`, `macros` and functions `in_bodies` it has, `problems` (what was not read), `axioms` (the axioms of the logic that its `"axioms"` in `Rattle.json` accepts), `unproved_files` (the files for another target, which no verdict covers) and its `functions`: `name`, `file`, `line`, `state`, `contract` (the clauses and marks that it has), `notes`, and some have `abi` or `up_to` |
| `test --json` | The report for a person, and after it one line: `proved` (always `false`), `success` and the `tests`, each with `target`, `kind` (`lib`, `bin` or `test`), `name`, `outcome` (`ok`, `failed` or `ignored`), `output` (of one that failed) and `note` (why, if the output does not say it). The doc tests are not run then, and a package that does not compile gives no such line |
| `doctor --json` | One object: `ok`, `errors` (how many) and `checks`, each with `name`, `status` (`ok`, `warning`, `error` or `skip`), `detail` and, where there is something to do, `remedy` |
| `try --json` | One object with the whole [answer](#try): `folder`, `compiler`, `compiler_runs`, `copy` (where the copies are), `packages` (each with `built`, how its library built; `dependency`, true for one that was read from this disk; its `dependencies` by `name`, `from`, `built` and `version`, or `why` it was not read; and its targets with their `status`, among them "builds, but a dependency is not whole", and the items that were set aside), `functions` and `files` (how many), `files_unchanged` and `files_unknown` (their names), `causes`, `walls`, `notes` and, where there is one, `nearest` and `prove_first` |

Every object of this table has a `version`, the number of its format (today each is 1), but for those of `build`
and `locate-project`, which have Cargo's keys only. (`metadata` has it as
`format_version` too, `status` and `test` as `format`, and `doctor` as `schema_version`, their older names, and `try` has
`set_aside` and `left_out_by_cfg` of each package as `set aside` and `left out` too.) What `vendor`
prints goes into `Rattle.json` and has none, and neither has the list of `proof-status --json` (`package`, `proved`, and `proof`,
the table of that name in `rattle.toml`). A key is added without a new number, so skip a key or a `reason` that you do not know; a
key that goes away or changes its meaning gives a new one.

## Add

`cargo rattle add` writes one entry into the `packages` of `Rattle.json` in the current
folder (it makes the file if there is none). The entry makes the crates of that package known.
A crate of yours can use one when its `deps` name it too, a step that Cargo does not have:
`add` ends with the name to write there. `add` takes a URL, a name or an address, or `--path DIR` for a folder
([below](#replacing-a-dependency)). `add`, `update` and `remove` write the file again with an indent of two spaces;
letters outside ASCII stay as you wrote them.

- **A URL** (`https://` or `file:///`): it downloads the archive, takes its sha256, reads
  the manifest inside, and writes the entry for that package and version.
- **A name** from an index, `NAME` or `NAME@VERSION`: it reads the package's file in the
  index you chose ([below](#choosing-an-index); a folder or an address) and writes the
  entry that the record gives, `version`, `url`, `sha256`, and `from` where the record has one:
  the project's address, which every `requires` of it with a `from` has to match, or the build
  stops. With no version it takes the
  newest that is not yanked. Nothing is downloaded: `vendor` and the build check the archive
  against the record's sha256. A yanked version that you name is added with a warning. A
  package that the index lacks, a version it lacks, and a package with every version yanked
  are refused, and nothing is written. If the record has `requires`, the packages that it needs,
  and those that they need, are added too, each at the least version that the `requires` read on the way ask
  for. It reads those of a release that it later passes over for a newer one too, so the list can hold a package
  or a version that the final choice does not need. `add` also does not try a newer release of a dependency to
  get round a conflict: where Cargo would find a set that fits, `add` can refuse, and adding a newer release of
  that dependency first (`cargo rattle add NAME@VERSION`) can settle it.
  An entry that is there already stays; if it is too old, nothing is written.
  Nothing is written either if a requirement asks for a newer version of the package that you add,
  if a package has the name of a crate in Rattle's standard library (`std`, `core`, ...) or of a Windows
  device, or if the requirements lead to more than 1000 packages. `add` downloads nothing: it
  reads the index and prints each package with its version.
- **An address** from an index, `ADDRESS` or `ADDRESS@VERSION` (any argument with a `/`
  that does not start with `https://` or `file:///`): for a remote index it looks up the
  short name by `from` in `search.json` (and verifies that the version's own record carries
  that `from`); for a folder index it reads the package files directly. If more than one
  name has that address, none is added and they are listed. After a `moved` record,
  `OLD_ADDRESS@VERSION` works on a folder index, while a remote index's `search.json` holds
  only each package's newest `from`.

Either way, and with `--path`, the package's crate is also named in the `deps` of your own crate, as
`cargo add` does, so that your code can `use` it. To `use` a crate of a package that came along as a
requirement, `add` that one too.

```console
$ cargo rattle add server --index ../index
cargo rattle: added server 0.1.0, from the index
cargo rattle: added datetime 0.1.0, which server needs
cargo rattle: added http 0.1.0, which server needs
cargo rattle: added http2 0.1.0, which server needs
cargo rattle: added runtime 0.1.0, which server needs
cargo rattle: named server in the `deps` of the crate hello
  sha256: 9dcf...
  wrote the entry into Rattle.json; nothing was downloaded, and `cargo rattle vendor` or the build checks the archive against this sha256
```

**What still needs the network.** With `--index FOLDER`, `add NAME` reads only that folder. The build,
`vendor` and `lock` then download each archive from the `https://` url of its record. These need no
network: `add --path DIR` (the package's own folder), `add file:///home/me/pkg-0.1.0.zip` (the archive
as a file), and, for an entry from an index, `vendor --archives DIR` with `NAME-VERSION.zip` in DIR,
after which the build reads the `path` entries that `vendor` prints.

`lock` is the step that downloads each archive, checks it against the sha256 and records
what it found. `add URL` asks no index: it names the required packages that `packages` lacks, and
`cargo rattle update` adds them.

`add` also prints any crate names of the added package that differ from its package name
(since a build names crates, not packages), and warns without refusing when two or more
packages in `Rattle.json` or its transitive `requires` provide a crate of the same name,
naming the packages and who asked for each.

### Choosing an index

There is no default index. An index is run by somebody, and what it lists is what you add,
so you pick one. Without a choice, `add`, `search` and `update` stop before they ask any
address, and say what to do:

```console
$ cargo rattle add flac_codec
cargo rattle: refused (index-none): no package index is chosen, and there is no default.
  An index is run by somebody, and what it lists is what you add. The first `add` trusts it;
  after that, the sha256 in Rattle.json holds what you got.
  known indexes, run by others and not by this project:
    maraca  https://maraca.dev/rattle-index/  (run by the maraca project)
  any other index works too: a folder, or an https:// address, in the format of
    https://github.com/rattle-foundation/rattle/blob/main/rfcs/0000-package-index.md
  this once:  cargo rattle add flac_codec --index maraca
  for good:   put this line into .rattle/config.toml, in this folder (for this project) or in
              your home folder (for all of them):
                registry.default = "maraca"
```

- **Once:** `--index maraca`, or `--registry maraca`. `maraca` is the name of a known index
  (the table `KNOWN_INDEXES` in `cargo-rattle`); `--index` also takes a folder or an
  `https://` address. A folder that is called `maraca` is not taken for the name (a cloned project may bring one): write `--index ./maraca` for the folder.
- **For good:** the line `registry.default = "maraca"` in `.rattle/config.toml`, in the
  project's folder or in your home folder ([Settings](#settings)). From then on `add`,
  `search` and `update` use it without another word. Your own `[registries.maraca]` there
  beats the table.
- **What you trust.** The index decides which name belongs to which archive, for the first
  `add`. After it, `Rattle.json` and `Rattle.lock.json` hold the sha256 of the archive you
  got, and a build checks it: an index cannot change the bytes of a version you already have.
  `update` leaves an entry alone whose sha256 is not the index's for that version, and says
  so; `add` of a name whose version is there already with other bytes prints a warning.

## Replacing a dependency

```console
$ cargo rattle add --path ../tiny
cargo rattle: added tiny 0.1.1 (../tiny)
  it replaces tiny 0.1.0 (https://github.com/you/tiny/releases/download/v0.1.0/tiny-0.1.0.zip) for every package that uses it
  to go back: cargo rattle add https://github.com/you/tiny/releases/download/v0.1.0/tiny-0.1.0.zip
  a build reads the folder as it is: there is no sha256 to check
```

`cargo add --path` adds a folder, and `[patch]` puts one in place of a dependency anywhere in
the graph. Here one command does both, because `packages` of `Rattle.json` is the list for the
whole graph: a package has one entry, whoever uses it. So there is no `[patch]` table. The
folder needs its own `Rattle.json`, with `name`, `version` and `crates`, and the entry holds the
path from the program's folder. A fork is replaced the same way: clone it and give its folder.
The version is the folder's, and `cargo rattle tree` shows the graph with it. When the version in
the folder changes, run the same command again: until then a build, `lock` and `update` stop and
say so. Do not commit such an entry unless the folder is in the repository too.

## Publishing to the index

The package index ([rfcs/0000-package-index.md](../../rfcs/0000-package-index.md)) is planned
as a Git repository, `rattle-foundation/crates-index`, with one JSON Lines file for each
package. It does not exist yet: without `--index` or `--registry`, `publish` and `yank` say so
and stop. Publishing is adding one line to one file. `publish` and `yank` make that
line and check it, on your machine, by the rules that the index's validator
(`.github/scripts/crate_index.py`) applies to the pull request, so that a refusal
comes before the pull request and not after it.

```console
$ cargo rattle publish --index ../index --url https://github.com/you/http/releases/download/v0.1.0/http-0.1.0.zip --license Apache-2.0
cargo rattle: wrote http-0.1.0.zip (48211 bytes); upload exactly this file
cargo rattle: publish http 0.1.0 (sha256 53d6..., 48211 bytes)
  ok    the record is valid, and is the one that the validator builds from the manifest in the archive
  ...
{"t":"owners","github":[{"id":1000001,"login":"you"}]}
{"t":"version","vers":"0.1.0","url":"https://github.com/you/http/...","sha256":"53d6...","size":48211,...}
...
Nothing was sent.
```

1. `cargo rattle publish` packs the folder (as `pack` does) and prints the entry. It
   needs `--url`, where the archive will be uploaded (a release asset: not GitHub's
   archive of a tag), and a license (`--license`, or `license` in `rattle.toml`).
   `--description`, `--repository`, `--from`, `--commit`, `--folder`, and
   `--repository-id` are optional (once a package has a `from` address, later versions
   must pass the same `--from` unless a `moved` record moved the package first;
   `--commit` and `--repository-id` require `--from`, and `--folder` requires both
   `--from` and `--commit`). `--commit`, `--folder`, and `--repository-id` are what
   the author states: neither `cargo rattle` nor the index's bot compares them with
   the repository yet, so a reader should not treat them as repository-verified.
   Without `--url`, the URL of a `github.com` `--repository` gives the release asset
   of this version.
2. Upload the archive it wrote. The same folder packs to the same bytes, so what you
   upload is what `publish` checked.
3. `cargo rattle publish --submit` (same arguments) asks the URL for the archive,
   refuses if the bytes are not the ones it hashed, and then, with your own `gh`
   login, forks the index, adds the line on a branch and opens the pull request.
   It prints those four steps before it takes the first. The bot then validates and
   merges. By hand, you add the printed line to the printed file yourself.

`publish` takes a folder, a `.zip` that `pack` made, or (as the RFC writes it) the
`https://` URL of an uploaded archive, which it downloads. `yank NAME VERSION REASON`
and `yank NAME VERSION --undo` (or `unyank NAME VERSION`) make the `yank` and
`unyank` records the same way. `owners NAME` lists the current owners of NAME, and
`owners NAME --add ID=LOGIN` or `owners NAME --remove ID` add or remove owners (the
bot will hold the pull request if an added owner has not approved it on GitHub, and
removing someone else waits for a maintainer). `move NAME ADDRESS` adds a `moved`
record so the project at NAME's current `from` address continues at ADDRESS: the
left address cannot be listed under another name (on a folder index `move` checks
this before opening a pull request; on an address index the bot checks it), and
every `moved` record waits for a maintainer. Nothing is ever sent without
`--submit`; the only other thing that calls `gh` is `gh api user`, a read, to learn
your numeric id. Give `--owner ID=LOGIN` to work without `gh`.

A new package's name is `package` or `owner__package`, where `-` counts as `_`: `publish` refuses
any other two underscores in a row, and one at the end.

For an index of your own, `--write` (with `--index FOLDER`) adds the lines to the folder's package
file and makes `search.json`, which `search` reads from the site that serves the folder: beside the
index files, or one folder up where the folder is called `index`. A new index folder needs
`config.json` (`{"schema": 1}`), `hosts.txt` (one download host a line) and `reserved.txt`. Serve
the folder and `search.json` as static files.
Nothing is written through a link inside the index folder, or through one that leads the folder
out of the git checkout that it lies in.

The index is read from `--index`: a folder (a checkout of the index repository) or an
address (default: the `main` of the repository on `raw.githubusercontent.com`). A folder
that is not there is refused (`index-missing`) before any file of it is looked for. What
is checked: the record's every field (version, `from` address, `commit`, `folder`,
`repository_id`, URL spelling, sha256, size 22 bytes to 32 MiB, crates named after
the package, `requires`, `rattle`, description, SPDX license, repository); the
manifest's keys; the names in the archive (V5: one top folder, no `..`, no Windows
device or Bazel file name, depth and length); the host of the URL against `hosts.txt`;
the name against `reserved.txt` and, for a folder index, against the other names (V2);
that the version is new, that you are an owner of an existing package, and that `from`
matches any earlier version (with a note when `repository_id` changes or is omitted,
since the bot holds that for a maintainer); that each `requires` exists and is not
yanked, and that each `deps` entry is a crate of the package, of Rattle's library, or
of a package in `requires`. What only the bot can check is left to
it, and `publish` says so: the contents of the zip beyond its names, a name's likeness
to others when the index is an address, and what the URL serves for the bot. Neither
`publish` nor the bot yet checks that an archive's files match the stated `commit`,
`folder`, or `repository_id` in the upstream repository.

## Status

`cargo rattle status` lists each function of the package and says what stands behind it. It reads the source and the files that `prove` left in `target/prove`, starts no compiler, and reads the source of a crate of ten thousand functions in well under a second. When a verdict is there to check, it also checks the compiler and the proof kit: the first time by their hashes, which takes a second or two, and later by the size and times of their files, from a seal that it keeps in your own folder (so it does not read them again; `cargo rattle prove --check-kit` and `doctor` read every file). `--all` adds the crates of dependencies, `--json` prints the same [for a tool](#json-for-tools), and `cargo rattle build` prints three lines that sum it up.

The report starts with the proof target, which is always `x86_64-linux` (`--json`: `proof_target`). It also lists the files that replace a module for another target, which no verdict covers (`--json`: `unproved_files` of each crate). They are found by their ending (`.windows.rt`, `.arm64-macos.rt`, `.aarch64-linux.rt`), so a module that only such a file declares is not in the list. Every file is named from the folder of `Rattle.json`, and one of a package elsewhere (`--all`) by its whole path.

| Word | Meaning |
|---|---|
| `proved` | A verdict that still stands (see below) covers the program, and the function states a contract |
| `proved-up-to` | The same, but a crate of the program declares foreign functions or accepts logic axioms (`"axioms"` in `Rattle.json`). Their contracts and axioms are assumed, and the line names them |
| `unproved` | It states a contract (a `requires`, `ensures` or other clause, or `#[total]` or `#[never_panics]`, also as a crate's default) that no verdict covers. Every `build` ends here |
| `no-contract` | It states none. Where a verdict covers it, that means only that it has no undefined behavior |
| `foreign` | Declared in an `extern` block, so it has no body here and its contract is assumed |
| `proved-alone` | It states a contract, and `prove` said `Proved` of its library with no program over it (`note: this proved a library alone`): no verdict of a program covers it, so some checks have not run. It is `unproved` again when a file, a feature, an axiom, the compiler or the kit changed, or `target/prove` is gone |
| `not-compiled` | The scan finds it, the proof does not name it, and it is under a `cfg` (a `.rs` file may have one): the compiler probably never saw it, so a verdict says nothing of it |

Every proof rests on the compiler, the proof checker and the standard library's contracts, so even `proved` is not "nothing is assumed" ([threat model](../../rattle/docs/THREAT_MODEL.md)). `proved` comes only from what the proof itself names. When every verdict exists, `prove` reads the list of functions that the compiler wrote of each crate's source (the `interface` line in `NAME.theorem.cache/Rattle-NAME-crate-src.oantt`, spelled `mod-Trait-name`, `impl-Type-name` and `impl-Trait-for-Type-name`) and writes it into the record. `status` says `proved` only for a function whose spelling is in that list, once, and that has no `cfg`, `cfg_attr`, `#[path]` or other attribute with a path on it, on its `impl`, its `trait` or any module above it or in its file; anything else that the scan finds is `unproved`, or `not-compiled` for a function under a `cfg` that the list leaves out. Where the compiler gives no list, no function is reported as `proved` (functions with a contract remain `unproved`, not `not-compiled`). A method in `impl Trait for Type` takes its contract from the trait, which `status` does not read: it says so, and the word is `no-contract`. The scan finds the file of `mod NAME;` as the compiler does: the children of a module are in the folder with its name (only the crate's root has them beside it), the file is `NAME.rt`, `NAME.rs` or `NAME/mod.rs`, and there is no `NAME/mod.rt`. A module with two such files is read from neither, and the crate's list names both. A `mod` with `#[path]` in a `.rs` file is not followed, and a name that is only in the folder in other case, or is a link, is no file. The compiler does not say which files it read, so this rule is the scan's own, and the name in the proof's list is all that ties a function to the proof. A file that starts with `#![cfg(test)]` holds tests. Functions that a macro or a `derive` writes, functions inside a body (of a function, a const or a static), files that no `mod` names and `tests/` are not listed, and the record says nothing of them. The crate's lines count the macros and the functions inside bodies (`--json`: `macros`, `in_bodies`). A `ghost` parameter alone is no contract. A line of an `asm fn` says that a verdict holds only for the processor of its `for`. A library is `proved` only through a program whose verdict covers it (alone it is `proved-alone`), and a crate with a setting that `prove` refuses (`proved: false`, `sliced: true`) keeps every program above it from counting. An attribute such as `#[trusted]` is not Rattle's and changes nothing; the line says so. Today `prove` makes no verdict for a program that calls a foreign function (it refuses with ``the program needs `NAME`, which is foreign``), so for foreign functions `proved-up-to` shows only where a crate declares foreign functions that its proved code does not call; it also shows whenever a crate accepts logic axioms via `"axioms"`.

`prove` asks the compiler which functions are foreign. `status` starts no compiler: it finds them by reading the source, which can miss some, and says so (`--json`: `assumptions_found_by` is `"source scan"`). A foreign function that a `cfg` leaves out of the build for Linux, such as one under `#[cfg(windows)]`, is not listed and is no assumption of a proof.

What it cannot see, it says: a function that a macro writes is not listed (the crate's line counts the macros), and functions only for tests (`#[test]`, or under a `#[cfg(test)]`) are counted apart. It does not say which functions the tests run, because nothing here runs them to find out.

**When a verdict still stands.** File times lie (`cp -p`, `tar x`, `git stash`, `touch`, a clock that went back, an edit within one tick), so `status` never looks at those of your package. When `prove` has made every verdict, it keeps a record in your own folder (`$CARGO_RATTLE_HOME/proved`, else `$XDG_CACHE_HOME/cargo-rattle/proved`, `%LOCALAPPDATA%\cargo-rattle\proved` on Windows, `~/.cache/cargo-rattle/proved`), under a name made from the project's absolute path, with the SHA-256 of each verdict, of every file that the proof read (the `.rt`, `.rs` and `.antt` files of `src/`, `specs/`, `lemmas/` and `proofs/` of each crate below the program and the files of `src/` that a source names, as the copies that the steps read held them, and the `Rattle.json` that names the crates, their dependencies and settings), of the compiler, and of the proof kit's `KIT.json`, which lists the sum of each file of the kit. `status` calls a program proved only if the record is whole and every one of those sums is the same now, with no file added or removed, if Linux finds `Rattle.json` and the folders by the names that they have now (a disk that ignores case still finds `proofs` once it is `Proofs`), and if the compiler and kit found (`--compiler DIR`, as for `prove`) are the ones that made the verdict. Otherwise the program is `unproved` and the line names the first thing that differs. A missing, cut or damaged record means `unproved`. A file edited and changed back to the same bytes still stands, whatever its time. `target/prove/record.json` is a copy for people to read and never counts, and neither does any record that came with a project: a project cannot say that it is proved. The kept record is refused if its folder or file is a link, belongs to another user, can be written by others or leads into the project. So a project that was cloned, copied or moved to another path, or proved on another machine or by another user, is `unproved` with "not proved here: run `cargo rattle prove`". Where there is no home folder (a container run as a user without one), `prove` still proves and says that `status` has no place to remember it: set `CARGO_RATTLE_HOME` there too. CI that wants a proof to stand across jobs sets `CARGO_RATTLE_HOME` to a folder outside the project that its jobs share.

## Remove

```console
$ cargo rattle remove NAME... [-p MEMBER] [--dry-run] [--archives DIR]
```

`remove` takes packages out of the `Rattle.json` in this folder, as `cargo remove` does:
each `NAME` out of `packages`, and out of the program's own `requires` if it is there. It
reads local files only. The removed packages' crates leave the `deps` and `test_deps` of your crates too.

```console
$ cargo rattle remove http
cargo rattle: removing http from `packages`
cargo rattle: note: no listed package requires ascii any more; if you do not use it either, remove it too
cargo rattle: wrote Rattle.json
  with Bazel: take it out of `use_repo` in MODULE.bazel and out of `deps` too, if it is there
```

- **All or nothing.** If `Rattle.json` lists one `NAME` nowhere, the command says so and
  writes nothing.
- **A package that another one needs stays.** `packages` holds the whole closure, not only
  what you use yourself, and Bazel stops the build when a required package is not listed. So
  `remove ascii` is refused while `http` requires it, and `remove http ascii` is not. When
  `ascii` is in your `requires` too, that line goes and the entry stays, as Cargo keeps such
  a package in `Cargo.lock`. The same holds for what another member of the workspace needs, since
  all members have one lock: `remove -p one tiny` is refused while the member `two`, or a package that
  it lists, requires `tiny`, unless `two` lists `tiny` itself. An optional requirement holds a package
  back only where a feature that is on by default uses it. Else the package goes, and a note names what
  may use it.
- **What a package requires** comes from its own manifest when that is on this machine (a
  `path`, a `file:///` archive, or one in `--archives`): its `requires` and its own `packages`, as in a
  build. Else it comes from `Rattle.lock.json`, and
  else from `target/packages/requires.json`, where `add NAME` notes what the index said about
  each archive it listed. So `remove` right after `add` keeps what the new package requires.
  When none of these knows, the command removes what you named and warns that it could not check.
- **`-p MEMBER`** picks the workspace member to change. At the root of a workspace it is
  needed, since the root lists no packages.
- **`--dry-run`** prints what would change and writes nothing.

Unlike Cargo, it does not write the lock file, as `add` does not: run `cargo rattle lock`.
It does not remove what nothing needs any more, because a program without `requires` does not say
which packages it uses itself; the note names them. `--dev`, `--build` and `--target` are
not there, because the manifest has no such tables. `MODULE.bazel` and `BUILD` files are not read.

## Metadata

`cargo rattle metadata [FOLDER]` prints one line of JSON about the package or program in
`FOLDER` (default: `.`), the way `cargo metadata --format-version 1` does for Cargo. It
reads local files only and never opens a connection. `--pretty` indents the JSON.

```console
$ cargo rattle metadata --pretty
{
  "version": 1,
  "format_version": 1,
  "root": {"manifest_path": "/work/app/Rattle.json", "package": null,
           "dependencies": [{"name": "http", "req": "0.1.0", "found": true, "compatible": true}]},
  "packages": [
    {"name": "http", "version": "0.1.0",
     "source": {"kind": "url", "url": "https://.../http-0.1.0.zip", "sha256": "932c..."},
     "status": "not-fetched", "local_path": null, "crates": null, "dependencies": null}
  ],
  "problems": []
}
```

- `version`, also called `format_version`, is 1. A field is added without a new number; a field is renamed or
  dropped only with a new one.
- `root.package` is the folder's own `name`, `version`, `crates`, `rattle` and `requires`
  when its manifest has them (a package, or a `rattle.toml` that `pack` can turn into
  one), and `null` for a program that only lists `packages`. `root.dependencies` are the
  names in `requires`; with no `requires`, every package in `packages`.
- `packages` is the program's `packages`, sorted by name: `name`, `version` and `source`
  (`url` and `sha256`, or the `path` as written) are exactly the entry. The RFC says that
  `packages` is the lock file, so the dependency graph is one list, and each package's
  `dependencies` name the others by `requires`, with `found` (the name is in `packages`)
  and `compatible` (the listed version meets the requirement by the RFC's rule: same first
  number, or same first two when it is 0; `null` when a version is not three numbers).
- **A package's own manifest is not in its entry, only in the archive.** So the command
  does not download: `status` says what it could read. `path`: the folder's `Rattle.json`
  was read. `archive`: an archive was found here (a `file:///` URL, or `NAME-VERSION.zip`
  in the folder of `--archives DIR`), its sha256 is the entry's, and its manifest was
  read; `local_path` is that file. `not-fetched`: no archive here, so `crates` and
  `dependencies` are `null` (unknown, not empty). `sha256-mismatch`: an archive was there
  with another hash, and it is not read. `unreadable`: the archive, folder or entry is
  broken, or its manifest names another package or version. `problems` says what: each has
  the `package` and a `message`.
- There is no flag to download. `pack` and `add` already tell you the hash; a build fetches
  and checks the archives.

## Tree

`cargo rattle tree [FOLDER]` draws the dependency graph that `metadata` reads, with the
lines of `cargo tree`. It takes the same `FOLDER` and `--archives DIR`, reads local files
only, and never downloads. An `https://` package that a build has fetched is read from
`target/packages` (in a workspace, of the root or of a member), so it needs no `--archives`.

```console
$ cargo rattle tree --archives ~/.cache/rattle
app v1.2.3 (/work/app)
├── http v0.1.0
│   ├── ascii v0.2.1 (manifest not available: not fetched)
│   └── core v0.1.0
└── web v0.2.0
    └── core v0.1.0 (*)

(*) package tree already displayed
```

- The roots are the same as `metadata`'s `root.dependencies`; each package's children are
  its `requires`, in name order. A package that was opened above is marked `(*)` and not
  opened again, as `cargo tree` does; a cycle ends at that mark. A package with no
  dependencies is never marked.
- A package whose own manifest is not on this machine is a leaf, and the line says why:
  `(manifest not available: not fetched)`, or the archive's hash is wrong, or it can't be
  read. That leaf does not mean that it has no dependencies. Put the archive in the
  `--archives` folder as `NAME-VERSION.zip` to open it.
- `(needs 0.2.0)` after a package means that the listed version does not meet the
  requirement, and `NAME (not in packages)` that a requirement names no listed package.
  Bazel stops the build on both; `tree` shows them.
- `--charset ascii` draws with `|--` and `` `-- ``. Without it, the boxes are used when the
  output can show them, and ascii when it cannot (some Windows consoles).

`cargo rattle tree -i NAME` (`--invert`) prints it the other way round: what depends on NAME, up to the
program, or to the members of a workspace.

## Lock

`packages` in `Rattle.json` already pins each package by version and sha256, and a build
reads nothing else (the RFC for packages: "`Rattle.json` is the lock file as well"). It
cannot hold more, because `crates.bzl` refuses every other key. What it lacks is what only
the archives say: which packages each one `requires`. `cargo rattle lock [FOLDER]` writes
that into `Rattle.lock.json` beside the manifest, so that the dependency graph, and the
check that it is met, need no archive. **A build never reads the lock file**, so a wrong
one cannot change a build; it can only make `--locked` refuse.

```console
$ cargo rattle lock
cargo rattle: wrote Rattle.lock.json (2 package(s))
$ cat Rattle.lock.json
{
  "format_version": 1,
  "requires": {},
  "packages": [
    {
      "name": "core",
      "version": "0.1.0",
      "source": {
        "kind": "url",
        "url": "https://example.org/core-0.1.0.zip",
        "sha256": "4c99..."
      },
      "requires": {}
    },
    {
      "name": "http",
      "version": "0.1.0",
      "source": {
        "kind": "url",
        "url": "https://example.org/http-0.1.0.zip",
        "sha256": "7592..."
      },
      "requires": {
        "core": "0.1.0"
      }
    }
  ]
}
$ cargo rattle lock --locked
cargo rattle: Rattle.lock.json is up to date
```

- **When it is written.** Only by `lock`, as `cargo generate-lockfile` does; `add` does not
  touch it, so after an `add`, `lock --locked` says what is new and `lock` writes it.
  The file is JSON because the manifest is, and sorted, so that a second run writes
  nothing (`unchanged`). A lock file with a later `format_version` is neither read nor
  written over: a later version of `cargo rattle` wrote it, and the message says so.
- **What it holds.** `packages`: each package of the manifest, by name, with `version`,
  `source` (`{"kind": "url", "url", "sha256"}` or `{"kind": "path", "path"}`, as the entry
  has it) and `requires` (name to least version, from the package's own manifest). Top
  level `requires` is the program's own, when its manifest has one.
- **What `lock` checks.** Each archive is taken as `vendor` takes it (a `file:///` url, else
  `--archives DIR`, else a download; `--offline` allows none) and its sha256 has to be the
  entry's. Then every `requires`, the program's and each package's, has to be met: the
  package is in `packages` (an optional one may be missing), with the same first number (or first two if that is 0)
  and at least the version asked, if one is asked. So `"0.0.1"` accepts 0.0.2, unlike Cargo, where `0.0.1` is
  that version alone. `requires` takes a plain version, such as `"0.1.0"`, and not Cargo's
  `"^0.1"`. What a package lists in `packages` of its own has to be in the program's `packages` too,
  as for a build, and so has an optional requirement that a feature uses which is on by default. If any
  package fails, nothing is written and every failure is
  listed. `build` does not compare these versions yet: it takes what `packages` lists.
- **`from`.** Where a `requires` names the `from` address of a package and the entry of `packages` has a `from` too, the
  two have to be the same: else `build`, `lock` and `lock --locked` stop and name both. An entry without `from` (as `add`
  writes it) is taken, and then nothing checks that it is the project that was asked for; its `sha256` or `path` alone
  says what it is.
- **Two at once.** A command that writes waits for another one that writes in the same folder, and says so: `build`,
  `check`, `test`, `run` and `watch` while they make files in `target` (not while your program runs), and `add`,
  `remove`, `update` and `lock` from the reading of `Rattle.json` to the writing. The lock is the system's, so a command
  that was killed holds nothing. Where it cannot be had (a folder that cannot be written, a file system without locks)
  the command goes on without. A second `prove` in one target folder is still refused.
- **`--locked`** writes nothing. It fails unless the lock file is the one that
  `lock` would write from the manifest: a package added, removed, with another version,
  url, sha256 or `path`, another `requires` of the program, or a lock file that is missing,
  not JSON or not of `format_version` 1. A `path` folder or an archive that is here (a `file:///` url,
  `--archives`, what a build downloaded) is read, and has to agree. An archive that is not here has
  only the lock's word for what it requires, and that word could have been edited: so `lock --locked`
  downloads the archive into a folder that goes away again and compares, and with `--offline` (or
  `--frozen`) it fails and says that it cannot tell. With `--locked`, `build` and the other commands
  download nothing for this check: they take `requires` from the lock, compare the sha256, and build
  what the archive with that sha256 holds. `build`, `check`, `run`,
  `prove`, `test`, `tree`, `metadata`, `bench`, `install`, `lock` and `vendor` all take
  `--locked` and `--offline`; `status` takes `--offline`.
- **`--frozen`**: `--locked` and `--offline` together, on `build`, `run`, `check`, `prove`, `test` and `bench`.
- **`--offline`**: no network connection. On `lock`, an archive that is not here is answered
  by the old lock file if that has the same version and sha256, else it is an error naming
  the package. On `build`, `check`, `run`, `prove` and `vendor`, a missing `https://` archive
  fails instead of downloading. On `test` and `install`, `--nofetch` is passed to Bazel.
- **Not done.** Reading the lock file in Bazel, which would change `crates.bzl`.
  Feature flags are not part of this. For a workspace, see "Workspaces" below.

## Vendor

`cargo rattle vendor [PATH]` copies the source of every package in the `packages` of
`Rattle.json` into `PATH` (default: `vendor`), one folder for each package, so that a build
needs no network. It does what `cargo vendor` does: the folder is written, the messages go
to stderr, and what to change in the build goes to stdout.

```console
$ cargo rattle vendor
cargo rattle: vendored core 0.1.0
cargo rattle: vendored http 0.1.0
{
  "packages": {
    "core": {
      "version": "0.1.0",
      "path": "vendor/core"
    },
    "http": {
      "version": "0.1.0",
      "path": "vendor/http"
    }
  }
}
cargo rattle: vendored 2 package(s) into /work/app/vendor; put the `packages` printed on stdout in place of the one in Rattle.json, and the build needs no network
```

- **Using it.** Cargo prints a source replacement for `.cargo/config.toml`. Rattle needs
  none, and a build reads no settings: `crates.bzl` already builds a package from a `path`, so the printed `packages`
  names each vendored folder by `path` (from the folder of `Rattle.json`), and you put it in
  place of the `packages` of `Rattle.json`. Bazel then fetches nothing. `path` entries are
  printed as they were.
- **What is checked, before anything is written.** Each archive must have the entry's
  `sha256` (a mismatch is refused, and so is a wrong archive in `--archives`, which is not
  replaced by a download), and it must pass the rules `publish` applies: one top folder
  `NAME-VERSION`, names that no system reads differently, no link, a manifest with that name
  and version. The folder of a `path` entry that has a `Rattle.json` must hold the package of that
  name and version, also if the entry is `optional`: a build that uses it would refuse it. All packages are checked and unpacked in a scratch folder first, and the
  command lists every package that failed. If one did, the vendor folder is not touched.
- **Where an archive comes from.** A `file:///` url; else `NAME-VERSION.zip` in `--archives
  DIR`; else a download from the `https://` url, as `add` does. `--offline` allows no
  download, and a missing archive is then an error that names the package.
- **An edited folder.** A build, check or prove compares each vendored folder with its
  `.cargo-checksum.json` and names the files that changed, are gone or were added. It warns and
  goes on with the files as they are, where Cargo refuses. A folder whose `.cargo-checksum.json` is gone is a `path`
  package like any other and is not compared, where Cargo refuses it.
- **`.cargo-checksum.json`.** Each vendored folder gets the file that `cargo vendor` writes:
  `{"files": {"src/lib.rt": "<sha256>", ...}, "package": "<sha256 of the archive>"}`, with
  the sha256 of every file in the folder (without this file) and that of the archive. It
  marks the folder as written by `vendor`, together with the `Rattle.json` that every vendored
  package has: only a folder with both is ever replaced or removed, so one that `cargo vendor`
  wrote into the same `vendor` folder is left alone.
  A Bazel build ignores it (`crates.bzl` reads only a crate's `src`, `specs`, `lemmas` and
  `proofs` folders), and `cargo rattle` only compares with it (above).
- **A second run** makes the folder match the program. A folder whose files, and whose
  `package`, are the archive's is `unchanged` and not written; one that differs (an edit, a
  new version) is `updated`, and gets exactly the archive's files. A folder with both files
  that no entry names, and no `path` entry points into, is `removed`, as `cargo vendor`
  deletes what it did not write; `--no-delete` keeps it. Anything else is never
  touched: if `PATH/NAME` exists without both (a folder or a file of yours, `vendor .` next to
  a `src/` folder), that is an error, it is listed with the others, and nothing is written.
  Running it again on the `packages` it printed removes nothing.
- **`--locked` and `--frozen`.** `--locked` refuses, before anything is written, unless
  `Rattle.lock.json` agrees with `Rattle.json` (see Lock). `--frozen` is `--locked` and
  `--offline`.
- **Not done.** `--versioned-dirs` (a program lists one version of a package, so the
  folders are named by package), `--sync` and `--respect-source-config` have nothing to
  act on yet.

## Update

```console
$ cargo rattle update [NAME...] [--precise VERSION] [--recursive] [--dry-run] [--manifest-path FILE] [--index INDEX]
```

Where a folder or a pipe stands in the place of a file of a local index, `update` and `audit` fail and name it: a package that the index does not have is a note of `audit`, and this is not one.

`update` takes newer versions of the packages in the `packages` of `Rattle.json` and
writes `Rattle.lock.json` again. `Rattle.json` is the lock that a build reads (the RFC
for packages: "`Rattle.json` is the lock file as well"), so the entries that move are
rewritten there: `version`, `url` and `sha256`, as the index's record gives them. Every
other key stays, and the file is written as `add` writes it (two-space indent). What a
version requires is read from the index, whose records hold `requires` from the archive's
own manifest, so no archive is downloaded.

```console
$ cargo rattle update
cargo rattle: adding ascii 0.2.0
cargo rattle: updating http 0.1.0 -> 0.1.1
cargo rattle: wrote Rattle.json
cargo rattle: wrote Rattle.lock.json (2 package(s))
```

It follows `cargo update` where it can:

- **The bounds** are those of the RFC: a version is within them when it is compatible with
  the one in the entry, which is the same first number, or the same first two while the
  first is 0, and not older. Without `NAME`, every package goes to the newest such version
  that is not yanked. A newer version outside the bounds is named, and left to you: change
  `requires` and the entry by hand, as for a breaking update in Cargo.
- **With `NAME`**, only those packages move. Another package moves only when a package that
  moves needs it (a `requires` that its version does not meet), and then to the least
  version that meets it, as the RFC's minimal version selection says, not the newest. A
  package that nobody lists yet is added the same way, also by an `update` without `NAME`, so a second one may take it on
  to its newest, where Cargo adds the newest at once. Cargo does the same: "Its transitive
  dependencies are updated only if SPEC cannot be updated without them."
- **`--recursive`** moves what `NAME` needs to its newest too.
- **`--precise VERSION`** sets one package to one version, newer or older, within the
  bounds. A yanked version is allowed, with a warning, as in Cargo.
- **`--dry-run`** prints what would change and writes nothing.
- **A version is skipped** when what it requires cannot be had within the bounds (a
  package that is fixed, a first number that would change, or a package that the index
  lacks). The next older version is tried. If nothing fits, `update` refuses, names the
  requirement, and writes nothing.

Where it differs, and why:

- It never removes an entry. Cargo drops a package that nothing needs from `Cargo.lock`,
  but a program that lists no `requires` needs all of its `packages`, so here the entry
  stays and a note names it.
- A package that only another package needs stays on the line of its entry too, also when nothing else needs that line.
  A newer version of the other that asks for the next line is skipped, and `update` says why; Cargo moves both.
- A `path` package, a package that the index does not have, and an entry whose `sha256` is
  not the index's for its version are left as they are, and the line says why. `cargo rattle audit`
  checks for that last one.
- A yanked version that is locked is kept and never moved to another yanked one.
- There is no `--workspace`, `--locked`, `--offline` or `--frozen`. Path packages and members
  never move, so `--workspace` would have nothing to do, and `--index` may be a folder, which
  needs no network. `-p NAME` is the spelling of `cargo update -p`: it means the dependency
  `NAME`, as the positional `NAME` does. In a workspace, `update` changes the packages of every
  member (see "Workspaces").

## Settings

```toml
# .rattle/config.toml
[alias]
up = "update --dry-run"                  # cargo rattle up
find = ["search", "--registry", "work"]  # or a list, when an argument has a space

[registries.work]
index = "../work-index"                  # a folder, or an https:// address

[registry]
default = "work"                         # used when there is no --index or --registry
```

As Cargo does with `.cargo/config.toml`, `cargo rattle` reads the file of the folder you are
in, of every folder above it, and of your home folder. The nearest file wins, key by key, with
the exceptions below. A relative `index` starts at the folder that holds `.rattle`. A file that is not TOML, or a value
of the wrong type, ends the command; a key that is not read gets a warning.

The file in your home folder is your own; every other one is a project's, which may have come
with a clone:

- When your `registry.default` and the project's name different indexes, `add` of a package
  name, `update`, `search`, `publish`, `yank` and `unyank` stop before they ask either: add
  `--registry NAME` (or `--index`), or change your own line. Building, testing and proving read
  no index and go on.
- A project does not replace your own alias of the same name, nor your own `registry.default`
  or the index that your file gives that name. The command says what it does not use.
- An alias of a project may not pass `--compiler` or `--index`, may not run `toolchain`,
  `install` or `uninstall`, and may not send anything (`publish`, `yank` or `unyank` with
  `--submit`), also not through an alias of yours. Using one is refused, with its file and the
  command: type it yourself if you trust it. What you type after an alias is your own.
- An index that a project chose (its `registry.default`, or the address of a
  `[registries.NAME]`) is used, and each command that reads it names it and the file:
  `cargo rattle: the index is work (/src/work-index), as /src/app/.rattle/config.toml says`.
  A folder that a project chose is not read through a link that leads to another computer.

- **Aliases** stand for a `cargo rattle` command and its arguments, never for a program of the
  system. What follows the alias is kept. An alias may use another alias; one that goes round
  is refused. A real command always wins, so an alias cannot change what `publish` does. As in Cargo, `b`, `c`, `r`, `t` and
`rm` are short for `build`, `check`, `run`, `test` and `remove` (an alias of yours with that name wins), and
`cargo rattle help COMMAND` is `cargo rattle COMMAND --help`.
- **Registries** are other indexes, in the form of the public one (a checkout of it is one).
  `add`, `publish`, `yank`, `unyank`, `search` and `update` take `--registry NAME`. A known
  index (`maraca`) needs no entry here: `registry.default = "maraca"` is enough (the same
  line, as one line of TOML). `--index` beats the default, and the two flags together are
  refused. `add`, `search` and `update` have no default when this file names none
  ([Choosing an index](#choosing-an-index)).
- **`--submit` works for the public index only.** With another registry, by flag or by default, and with
  another address in `--index`, it is refused before anything is read or sent, so a private package is not shown
  to everyone. A folder in `--index` counts as your checkout of the public index: give no `--submit` for a private one.
  Without `--submit` you get the line to add to your index.

A command reads one index: a dependency cannot say which registry it is from, because
`Rattle.json` has no key for it. There are no tokens. A build reads no settings: it takes the
`url` and `sha256` of `Rattle.json`.

## Search

```console
$ cargo rattle search [QUERY...] [--limit N] [--index INDEX | --registry NAME]
$ cargo rattle search parser
http = "0.1.1"    # An HTTP/1.1 parser
```

`search` lists the packages matching every word of `QUERY`, ignoring case — in the name
or description, and for any word containing `/` in the package's address (`from`) as well
— the best match first: the name or address that is the query, then names that start with
it, then names that have it, then the rest, and by name within each. Each line is
`name = "version"`, the newest version that is not yanked (the one `add` would pick), and
the description after a `#`. A package whose every version is yanked is shown with its
newest and `(yanked)`.
Nothing found prints a line on stderr and exits 0. Text from the index is cleaned before it
is shown: a character that no record may hold becomes `?` or U+FFFD, so a description cannot
move the cursor.

Where it follows `cargo search`: the output, `--limit` (10 by default, at most 100) and
`--index`. Where it differs, and why:

- **The index cannot be listed over HTTPS.** Its files can only be asked for by name (RFC,
  "Reading it"). For an address, `search` reads the `search.json` that the site of the
  index serves, a list of `{"name", "version", "description", "yanked"}`: one folder above
  `index/`, or beside the index files when they are at the top of the site (`maraca` serves it at
  `https://maraca.dev/rattle-index/search.json`). There is no default index
  ([Choosing an index](#choosing-an-index)). When the index is there but that file is not
  served, `search` says so and names the way out: `--index FOLDER`, a checkout of the index, which is read
  package file by package file and needs no network.
- **The search is by words in the name and the description**, done here, not by a server
  (the RFC has none). There are no keywords or categories in a record.
- **`search.json` is not trusted**: it is at most 4 MiB, each entry has to have the form
  above, and one that does not ends the command.
- A value of `--limit` outside 1 to 100 is refused.

What this version cannot read in an index is left out, with a warning that says why, and the rest is used: a version
whose `requires` it does not know (`add` takes the newest one that it can read, `update` moves to none that it
cannot), and in `search` also a whole package file or entry. Where nothing else is left, the command refuses, as it
does for a version that you name, as in `add NAME@VERSION`.


## Workspaces

A workspace is several programs and packages that share one lock file. The root is a folder
whose `Rattle.json` has the key `workspace`, as Cargo's root has `[workspace]`:

```json
{"workspace": {"members": ["apps/*", "libs/core"], "exclude": ["apps/old"]}}
```

Each member is a folder with a `Rattle.json` of its own: a program with `packages`, or a
package with `name`, `version` and `crates`. That file is the one that Bazel reads, so it
is not changed. `Rattle.lock.json` is written once, at the root, for all members.

```console
$ cargo rattle lock                 # at the root, or in any member: the lock is the root's
cargo rattle: wrote Rattle.lock.json (2 package(s))
$ cargo rattle tree --workspace     # one tree for each member, as `cargo tree --workspace`
$ cargo rattle tree -p server       # a member, by its `name` (a program has none: use its path)
$ cargo rattle test --workspace --exclude web
```

- **Members.** `members` lists paths and globs (`*`, `?`, `[...]`, and `**` for any depth)
  from the root, with slashes. A glob takes the folders that have a `Rattle.json` and
  skips the others and the hidden ones; a path without a glob has to be such a folder.
  `exclude` removes folders again. `default-members` are the ones that a command takes at
  the root when you name none (all members otherwise). In a member's folder a command takes
  that member alone, as in Cargo.
- **Refused.** A member that is outside the root (`..`, an absolute path, a link that
  leaves it), the root itself as a member, an explicit path that is listed twice (a glob and
  a path that name one folder are one member), a member that has a `workspace` of its own,
  two members with one `name`, a folder below the root that is neither a member nor
  excluded, and any unknown key of `workspace`.
- **The root holds only `workspace`.** crates.bzl refuses every key of a `Rattle.json` that
  it does not know, and `workspace` is not one, so a root that was a program too could not be
  built. Put the program in a member folder. The root is read by this command alone.
- **One version of each package.** A program has one version of each package (the RFC,
  "Versions"), and so does a workspace: if two members list `http` with another version,
  url or sha256, every command refuses and names both. Its features may differ: each member
  builds with its own. A `path` is compared from the root,
  so `../../libs/core` and `../../libs/../libs/core` are one. A member may list another
  member by `path`, as any path package.
- **The lock.** It is the lock of a program, with `members`: for each, its `path` and what
  its own `requires` asks for (the top-level `requires` is empty). `lock --locked` names a
  member that was added, removed or changed, and each member's requirements are checked
  against the one list of packages. A program that is not in a workspace gets the lock that
  it always had.
- **`build`, `check`, `run`, `test`, `bench`, `doc` and `clean`** at the root run in each of the `default-members`, one after the
  other, as if from the member's folder; so do `--workspace`, `-p NAME` and `--exclude NAME`, from the root or from
  a member. The first that fails ends the command, which names the members that were not run;
  `test --no-fail-fast` runs them all and fails at the end. A member without `crates` (Bazel builds its targets)
  is named and left out. `run` takes the one chosen member that has a program. `check --message-format json` and
  `test --json` answer for one package, whose last line says how it ended, so with several members they are
  refused: name one with `-p` (Cargo prints one stream for all). Unlike Cargo, each member keeps its own
  `target` (`--target-dir` gives one for all), and `--features` goes to each. `doc` writes the pages of all members into
  the root's `target/doc`, with one list of the crates. The rest of the commands for one package are run in a member, not at the root.
- **`prove` and `status`** at the root take every member, not only the `default-members`. `prove` also goes on
  after a member that failed, and ends with each member by name: proved, proved up to assumptions, or not
  proved. Its last line says `Proved the workspace` only if this run proved every member and every target of
  each: with a member that lists no `crates`, a library or program that `--lib` or `--bin` left out, or a folder
  of programs that cannot be listed, the line names the members, says `but not the whole workspace` and lists what
  was not proved. `prove` cannot prove the programs of `tests/`, `examples/` and `benches/`: where there are some,
  the sentence says so (`Proved the workspace without its tests/ and examples/`), and the note of each package
  counts them; `targets_not_proved` in the JSON names them. A member that was asked for and not proved, or not asked for, ends the command with a
  status other than 0, but for `-p NAME`, which proves that member and says nothing of the
  workspace (in a member, `-p` keeps its other meaning: that package's tests too). `--fill`, `--keep-proved`
  and `--message-format json` are for one member.
- **Commands.** `lock`, `vendor` and `update` take the whole workspace, as `cargo generate-lockfile`
  and `cargo vendor` do. `vendor` makes one vendor folder and prints, for each member, the
  `packages` to put in its `Rattle.json` (`path`s from that member's folder). `update` writes
  every member's `Rattle.json` that lists a package that moves, and adds a package that a
  moved one now needs to the members whose `packages` reach it. `tree` and `test` take
  `--workspace`, `-p NAME` and `--exclude NAME`. `test` runs the targets below each selected
  member's folder (a member has to be inside the Bazel module). `metadata` prints all members
  under `workspace` (`root`, `members` with their `path`, `name`, `package` and direct
  `dependencies`, `default_members`); its `root` is the member that you are in, and at the
  root of the workspace it has no package. All of these fields are new, so `format_version`
  stays 1.

Where it differs from Cargo, and why:

| Cargo | `cargo rattle` |
|---|---|
| the root may be a package too (`[package]` with `[workspace]`) | the root holds only `workspace`: crates.bzl would refuse the key in a program that Bazel reads |
| several versions of a package in one lock | one: a program has one version of each package, and the workspace shares its lock |
| `[workspace.dependencies]`, `[workspace.package]`, `workspace = true` | not here: no RFC has them, and crates.bzl would refuse each |
| `package.workspace` points a member at its root | not here: the root is found by walking up from the folder |
| `cargo update --workspace` | nothing to do: path packages and members never move |
| `cargo metadata` has `workspace_members` and `resolve` | `workspace.members`, with `packages` as for a program |
| `cargo test -p NAME NAME_FILTER` filters single tests | `-p` picks the Bazel targets below a member's folder; the filter is a text in the label, as for `test` |
| `-p` takes a package spec with a version | `-p` takes a `name`, or a member's path (a program has no name) |

## Design notes

- **A crate is named by its package.** A package name is lowercase letters, digits, `-` and `_`,
  starting with a letter, and the names of Windows' devices (`con`, `nul`) are refused. In a crate's
  name each `-` is a `_`, as in Cargo, so `a-b` and `a_b` are one name: a program, a lock file, a
  workspace and `requires` hold only one of them, and it is not the program's own. There is no
  `package = "..."` to rename a dependency.
- **`pack` checks the name and the version before it writes.** Both become the archive's file
  name, so a name that breaks the rule above, or a version with a slash, a space
  or a control character, is refused with a message. Whether the version is three numbers is
  the index's rule, and `publish` says so (`vers-form`).
- **`pack` synthesises a manifest** from `rattle.toml` + `BUILD.bazel` when no
  `Rattle.json` is present, so an existing repo can be packed today without
  first adopting the new format. If no crate there fits the repo's name (a repo `rattle-json` with
  the crate `json`), the package is named by its crate.
- **Build wiring is excluded from packages.** `crates.bzl` regenerates the
  build file from the manifest, so a package carries none: `pack` skips
  `BUILD.bazel`, `.bzl` files, and workspace metadata (plus `.git`).
- **`add` writes what the build checks again.** The dependency entry holds the
  archive's sha256, and `cargo rattle build` and Bazel check it, so the bytes
  cannot change after `add`.
  Before it writes, `add` applies the rules to the archive that `publish` and
  `vendor` apply (one top folder `NAME-VERSION`, names that no system reads
  differently, no link, a manifest of the right form), so it never writes an
  entry that `vendor` would refuse. A download has a time limit and a size
  limit, and a download that fails says why and writes nothing.
- **32 MiB cap** mirrors `crates.bzl`'s `MOST_BYTES`: a package is source
  code, not a binary distribution.
- **`pack` says which files Git ignores.** They go into the archive like every other file of the folder, and a note
  names them, since a file with a password is often one of them. If Git can't say (the folder is somebody else's, or
  the repository is damaged), a note says that.
- **`pack` is reproducible.** Every entry has a fixed time and mode, the system that
  made it is always Unix, the entries are in the order of their names, and the files
  are stored, not deflated (a zlib build changes deflate's bytes). So the same files
  give the same sha256 whatever their times, whatever the system's order of a folder
  and whatever machine or Python packs: anyone can pack a commit and compare the hash
  with the index's, and `publish --submit` can check an upload against a second
  packing. The 32 MiB cap is on the archive as stored.
- **The rules are copied, not imported.** `stack/` programs do not read `.github/`,
  so the index rules in `cargo-rattle` are a copy of the validator's, and the tests
  hold both to the validator's own vectors (`tests/fixtures/index_build.json`) and,
  when the validator is in the tree, to its verdict on every entry that `publish` and
  `yank` print.

## Running tests

`cargo rattle test` runs tests; it proves nothing. `cargo rattle prove` proves.

### In a package

In a package (a `Rattle.json` with `crates`, as `new` writes it) it runs the `#[test]` functions as
`cargo test` does, without Bazel, on Linux and Windows:

```console
$ cargo rattle test [FILTER] [-r] [--lib] [--bin NAME] [--test NAME] [--no-run] [--json] [-- ARGS]
```

- **What runs:** the unit tests of the library and of each program (in `src/`, also in
  `#[cfg(test)] mod tests`, private functions included), then each `tests/NAME.rt` or
  `tests/NAME/main.rt`, which sees only what the libraries make public, then the doc tests. The tests of
  other packages do not run. A module that test programs share is `tests/common/mod.rs`.
- **What is left out:** Rattle builds with `panic=abort`, so a test behind `cfg(panic = "unwind")` is not in the
  build. After the results, `test` says how many such tests the source has ("at least N": one that a macro writes, or
  that also needs a feature, is not counted), with `-v` their names, and `--json` has them as `left_out`. They do not
  fail the run.
- **After `--`:** `FILTER`, `--exact`, `--skip`, `--nocapture`, `--show-output`, `--ignored`,
  `--include-ignored`, `--list`, `--test-threads N` (default: `$RUST_TEST_THREADS`, or one for each processor that
  `test` may use, a container's quota counted) and `--quiet`.
- **Each test has a process of its own**, since a panic ends a Rattle program. So a crash (a stack
  overflow, a bad pointer) fails that test with its exit status, and the others run. A test that runs
  for over 60 seconds is named, and waited for.
- **A test can start its own program again** (`std::env::current_exe`), with arguments of rustc's harness: a
  filter, `--exact`, `--ignored`, `--include-ignored`, `--list`, `--nocapture` and `--test-threads`. The tests that
  were chosen then run one after the other in that process, which prints how many passed. A `#[should_panic]` test
  cannot run that way.
- **Do not end a test with `std::process::exit`.** The harness says by the statuses 50, 51 and 52 that a
  test returned, returned an error, or was not found, so a test that exits with 50 counts as passed.
- **With `--nocapture`** what a test prints comes out as it runs. A `#[should_panic(expected = ..)]` test
  then writes standard output and standard error into one pipe, so that its message is still compared.
- **Exit status** 101 if a test fails or the package does not compile. The first test program with a
  failure ends the run; `--no-fail-fast` goes on, to the doc tests too.
- **`--json`** prints the tests and their outcomes after the report, on one line [for a tool](#json-for-tools).
- **Checks:** as in `build`, each index, sum, division and shift is checked as it runs, so an overflow
  fails the test with its message and place. `--unchecked` leaves the checks out of plain Rattle, and the
  messages of `panic!` and `assert!`: there a test with `#[should_panic(expected = "..")]` fails. A compiler
  from before 23 December 2026 (preview 2) has no checks and prints no panic message, and `test` says so first.
- **`--release`** builds with every optimization pass. Unlike `cargo test --release`, the checks and
  `debug_assert!` stay and `cfg(debug_assertions)` holds, as with `build --release`. On Windows it needs a compiler package with `std/*.rtg`. It is refused on a Mac.
- **Examples** (`examples/`) are built by `build --examples` and run by `run --example`; `test` does not build them.
- **Not supported, and refused:** `--benches`, `--examples`, `--all-targets`, and a test program with its own
  `main` (Cargo's `harness = false`). `--workspace` and `-p` are those of [a workspace](#workspaces).
- **`prove` proves the test functions too**, as every proved build of Rattle does. So a test has to
  keep the `requires` of what it calls: a `#[should_panic]` test that calls past one passes in `test`
  and makes `prove` fail. Tests need no contracts of their own.

The compiler does the work: `--tests` keeps a crate's tests (without it they are erased), `test-list`
names them, and a harness like [the one of the Bazel rules](../../rattle/bazel/harness) calls one.
What is built is in `target/debug/test/`, or in `target/debug/test.d/` if a local crate is named `test`.

### In a Bazel module

```console
$ cargo rattle test [FILTER] [--target LABEL] [--no-run] [-- BAZEL-ARGS]
```

In a Bazel module a crate's tests are a target of the rule `rattle_test`
(`rattle/bazel/rules.bzl`), which runs each `#[test]` in a process of its own. `test`
finds the `rattle_test` targets of the Bazel module that you are in (it looks for a
`MODULE.bazel` upward from the current folder, and lists the targets with `bazel query`,
leaving out those tagged `manual`) and runs `bazel test` on them. It proves and runs
nothing itself. Install Bazelisk as `bazel`, or name the program in `$BAZEL`.

It behaves like `cargo test` where Rattle lets it:

- **FILTER** keeps the test targets whose label contains it. This is not Cargo's rule:
  Cargo filters single tests by name, and here a target runs all the tests of its crate,
  so the smallest unit is a target. `--target LABEL` names a target directly.
- **`--no-run`** runs `bazel build` on the targets, so they are compiled (and proved,
  for a proved crate), and no test runs.
- **The summary line** is `test result: ok. N passed; M failed; K ignored; T test
  targets`, summed from the targets' `test.log` files. Bazel's own output comes first.
- **The exit status** is 0 when every test passed and 101, as for `cargo test`, when a
  test failed or Bazel could not finish. A refusal (no module, no target) is 1, as for
  the other commands.
- **After `--`** the arguments go to Bazel: `cargo rattle test -- --define checked=off`.

Checked once for real, on 2026-12-21: with Bazel 9.3.1 and a compiler built from commit
441618f2, `cargo rattle test stack_test` in `rattle/` ran `//tests/runner/stack:stack_test` and
`//compiler/base/stack/tests:stack_tests_run`, and printed `test result: ok. 6 passed`.

### Doc tests

```console
$ cargo rattle test --doc [FILTER] [--compiler DIR] [-j N]
$ cargo rattle test --no-doc
```

As `cargo test` does with rustdoc, `test` also runs the code examples in the doc comments
(`///` and `//!`) of the libraries of the package that you are in, after the test targets
pass (`--no-run` and `--target` skip them). The package is the nearest folder at or above you with a
`Rattle.json`, or the one that `--manifest-path` names; its libraries are the `crates` that have a
`src/lib.rt` (or `lib.rs`). An example runs in the package's folder. `--doc` runs only the examples and
needs no Bazel.

Each example is built as a program of its own that depends on the library (and on the
library's other crates of the package), with `rattle build --unproved`, and run. The compiler
is the one that `build` takes ([which one](#start-a-program)). Examples and no compiler is a
refusal (exit 1), not a pass. **Nothing is proved here**: an example tries what the library does, and
only `cargo rattle prove` (or a Bazel build) proves.

Rustdoc's rules, as far as Rattle has them:

- **Which fences.** A fence of three or more backticks or tildes, bare or with `rust` or
  `rattle` and the words below. Any other word (`text`, `console`, `antt`) makes it not an
  example. Indented code blocks are not examples.
- **`ignore`** (and `ignore-WORD`) is listed as ignored and never built. **`no_run`** builds the
  example and does not run it. **`compile_fail`** passes if the build fails. **`should_panic`**
  passes if the program panics (it is aborted by an illegal instruction: status 132, or the
  signal 4). `test_harness` is listed as ignored. The `editionYYYY` words are accepted and mean
  nothing.
- **Hidden lines.** A line that starts with `# ` (or is only `#`) is compiled and, in a
  rendering, hidden; `##` is a visible `#`. `#[attr]` and `#![attr]` lines are not hidden.
- **`fn main`.** An example with no `fn main` is put into one, with its `#![...]` and
  `extern crate` lines above it. One that ends in `(())`, as `Ok::<(), E>(())` does, is put into a
  function that returns a `Result`, so it may use `?`. An example that names the library and has no
  `extern crate` gets one for it. The example names the library by its crate name
  (`use tiny::add;`), and its dependencies in the manifest are in reach as well.
- **Names.** `test src/lib.rt - inner::twice (line 14) ... ok`: the file from the package,
  the item's path (empty for the docs of the crate root), and the line of the opening fence.
  FILTER keeps the tests whose name has that text. The summary is
  `test result: ok. N passed; M failed; K ignored; F filtered out`, and a failure prints the
  compiler's or the program's output; the exit status is 101 if one failed.
- **Which files.** The root and the files that it reaches through `mod name;`
  (`name.rt`, `name.rs` or `name/mod.rs`), not a module with a `#[path]`.

Not supported: `/** */` doc comments and doc comments from macros. The scan reads lines, not Rattle: a `///` line
inside a raw string, or braces in a raw string, can confuse the name of a test, never what runs.
The examples are not run by Bazel, so they do not show in `bazel test //...`.

The `stack/` crates are not in a Bazel module of their own: `stack/test.sh` (rustc) and
`stack/rattle.sh` (the Rattle compiler, unproved) run those.

## Benchmarks

```console
$ cargo rattle bench [FILTER] [--bench NAME] [--no-run] [--sample-size N] [--warm-up-time SECONDS] [--compiler DIR]
```

As `cargo bench` does, `bench` builds the programs in the `benches/` folder of the package that
you are in (`benches/NAME.rt`, or `benches/NAME/main.rt`; `.rs` too) and reports how long each
takes. A benchmark is a whole program with a `fn main`, and it names the package's libraries by
their crate names (`tiny::add`), as the doc tests do. It is built with the same command as a doc
test, `rattle build --unproved`, against every library crate of the package, with the compiler that
`build` takes ([which one](#start-a-program)). Benchmarks and no compiler is a refusal (exit 1), also
with `--no-run`. A benchmark is built without `-O3`, and `bench` has no `--release`. Nothing is proved
here.

```console
$ cargo rattle bench
     Running benches/sum.rt
Benchmarking sum: Warming up for 1.0000 s
Benchmarking sum: Collecting 20 samples (one run of the program each)
sum                     time:   [12.318 ms 12.502 ms 12.711 ms]
                        change: [-1.2213% +0.4120% +2.1402%] (p = 0.71 > 0.05)
                        No change in performance detected.
Found 1 outlier among 20 measurements (5.00%)
  1 (5.00%) high mild
```

**What is measured, and what is not.** One *sample* is one run of the whole program, timed with
`time.perf_counter` of this command from the start of the process to its end. That includes the
loading of the program and its start-up; the time in `fn main` is not separated out. So `bench` fits programs that run for milliseconds or longer; it cannot tell you the cost of
one call of a function, as criterion does by repeating a closure, and a benchmark that wants that
loops inside `main` itself. A clock inside the program is not used: a program that
timed itself with `std::time::Instant` would have to be written for it. The program's standard
output is dropped; its standard error is shown if it fails. It runs with the package folder as its working directory, as Cargo runs a
bench target, and with no input.

The numbers follow criterion's user guide ("Command-Line Output", "Analysis Process"), with the
differences named here:

- **Warm-up.** The program is run again and again for `--warm-up-time` seconds (default 1; at
  least one run), and these runs are not counted. Criterion warms up a loop for 3 seconds.
- **`time: [low mean high]`.** The mean of `--sample-size` runs (default 20, at least 10, as
  criterion's rule), with a 95% confidence interval from 2000 bootstrap resamples (criterion
  takes 100,000, and fits a line through its samples for the middle number). The random draws
  use a fixed seed, so the same samples print the same numbers.
- **Outliers.** Tukey's fences, 1.5 and 3 times the interquartile range, counted as `low
  mild`, `low severe`, `high mild`, `high severe`. They are reported and kept in the data.
- **Change.** Each run saves its samples in `target/rattle-bench/NAME.json` (a list of nanosecond
  times, format 1) of the package, and the next run compares with them: the relative change of the
  mean with its 95% bootstrap interval, and a p-value from a bootstrapped t-test on the two
  sets. `p < 0.05` and both ends of the interval beyond 2% (criterion's guide) is "Performance
  has improved." or "has regressed."; `p < 0.05` and less is "Change within noise threshold.";
  otherwise "No change in performance detected." Samples that are in the file and cannot be read
  are said so on standard error, and replaced. The saved file is from this machine: compare
  runs of one machine only. `--save-baseline` and `--baseline` are not there; the last run is
  the only baseline.
- **Selecting.** FILTER keeps the benchmarks whose name has that text; `--bench NAME` (repeatable,
  `*` and `?` match) names targets, and a name that matches none is refused. `--no-run` builds and
  prints where each program is (`target/rattle-bench/NAME.bin`). The benchmarks run one after the
  other, because they share the machine. The first one that fails (it did not build, ended with a
  status other than 0, panicked, or ran for more than 10 minutes) stops the run with exit 101,
  as `cargo bench` stops at the first executable that fails.

The programs and samples are written into `target/` of the package, and `pack` leaves that
folder out of an archive, as `cargo package` does.

Not there: `--save-baseline`, `--baseline`, throughput, plots, `#[bench]` functions inside a library, and
benchmarks of a package that is not a folder with a `Rattle.json`.

## Installing a program

```console
$ cargo rattle install --path DIR [--bin NAME] [--root DIR] [--force] [-- BAZEL-ARGS]
$ cargo rattle install --list [--root DIR]
$ cargo rattle uninstall NAME... [--root DIR]
```

**A package** (DIR has a Rattle.json that lists `crates`, and no `MODULE.bazel`): `install --path DIR` builds
its program as `build --release` does, so nothing is proved, and copies it into `ROOT/bin`. `--bin`, the
features flags, `--compiler`, `--offline` and `--locked` are those of `build`; with several programs `--bin`
picks one.

**A Bazel module.** A Rattle program is a `rattle_binary` target (`rattle/bazel/rules.bzl`) of it.
`install --path DIR` lists the module's programs with `bazel query`, runs `bazel build` on
one, and copies the executable that Bazel made into `ROOT/bin/NAME`. It builds nothing else
and adds no way to skip a proof: a proved program is proved by that build. Install Bazelisk
as `bazel`, or name the program in `$BAZEL`.

- **Which program.** Without `--bin`, a module with exactly one program installs it; with
  several, the command stops and lists them. `--bin NAME` picks one by target name, and
  `--bin //package:name` names a label that is taken as it is (also a target tagged
  `manual`). The harnesses that `rattle_test` makes (`NAME_harness`, `NAME_io_harness`) are
  not programs. The file is named after the target.
- **Where.** `ROOT` is `--root`, else `$CARGO_INSTALL_ROOT`, else `$CARGO_HOME`, else
  `~/.cargo`; the program goes into `ROOT/bin`, which is made if it is missing. A warning
  says so when that folder is not on `PATH`.
- **What is written.** The file is copied to a name of its own in `bin/` and moved into
  place, so a failed copy leaves the old program. `ROOT/.rattle-install.json` records, for
  each program, its package and version (from the module's `Rattle.json`, if it has one),
  the folder and the label. A record that is not in this format is refused and never
  overwritten.
- **`--force` (`-f`).** Without it, `install` refuses (before it runs Bazel) a program that the
  record has, and a file in `bin/` that it did not write. With it the file and its record
  are replaced; a folder in the way is never replaced.
- **`--list`** prints `NAME vVERSION (FOLDER)` for each recorded program and builds nothing.
- **`uninstall NAME...`** removes those files and records. It removes only what the record
  names, so `uninstall ../x` or a file that Cargo put there is refused, and a refusal
  removes nothing.
- **After `--`** the arguments go to `bazel build`, and to `bazel info bazel-bin`, which says
  where the output is: `cargo rattle install --path . -- -c opt`.

**What is not here.** `cargo rattle install NAME[@VERSION]` is
accepted and refused: a package archive holds crates and no build file, and no RFC says
which program a package builds or where its build file comes from, so there is nothing to
build from an archive. The RFC has to answer that first (the manifest would need a field for
the program, and `crates.bzl` and the index validator would learn it). `--git`,
`--registry` and installing without `--path` are not there either.

Differences from `cargo install`, each deliberate:

| `cargo install` | `cargo rattle install` |
|---|---|
| `NAME` is a crate on crates.io | `NAME` is refused for now; only `--path DIR` works |
| installs every program of the package | one program: `--bin` picks it |
| builds with `cargo build --release` | the same for a package; a Bazel module with `bazel build`, flags after `--` |
| records in `.crates.toml` and `.crates2.json` | records in `.rattle-install.json`; Cargo's two files are never touched, so the two tools do not read each other's installs |
| `--version`, `--bin`, `--bins`, `--example`, `--features`, `--target`, `--debug`, `--no-track`, `-j`, `--git`, `--index`, `--registry` | only `--bin`, `--root`, `--force`, `--list`, `--locked` and `--offline`; `--version` is accepted for a name and refused |
| `--root` also reads `install.root` of Cargo's config | `--root`, `$CARGO_INSTALL_ROOT`, `$CARGO_HOME`, `~/.cargo` |
| `cargo uninstall NAME` takes a package, with `--bin` | `uninstall` takes the names of programs |
| `cargo install --list` shows packages and their programs | `--list` shows programs |
| reinstalling the same version is ignored | it is refused unless `--force`, whatever the version |
| a program is `NAME.exe` on Windows | Rattle programs are Linux executables; the file is named after the target |

## Toolchains

`cargo rattle toolchain` keeps several compilers and chooses one, as rustup does. A toolchain is
a compiler package: a folder with `rattle` and `std/`, the one that `--compiler` names. You
install a published version by its name, or an archive that someone gives you with its sha256,
or you link a folder that you built.

```console
$ cargo rattle toolchain list --available                         # what is published
0.1.0            ...         latest
0.1.0-preview.4  2026-12-27  preview
0.1.0-preview.3  2026-12-25  preview
0.1.0-preview.2  2026-12-23  preview
0.1.0-preview.1  2026-12-22  preview
$ cargo rattle toolchain install 0.1.0                            # or v0.1.0, or latest
$ cargo rattle toolchain update                                   # the newest, and the default
$ cargo rattle toolchain link dev /work/compiler                  # a folder; it stays where it is
$ cargo rattle toolchain install a1 a1.tar.gz --sha256 988fe8...  # a file or an https:// URL
$ cargo rattle toolchain list
0.1.0 (default)
a1
dev -> /work/compiler
$ cargo rattle +dev bench                                         # for one command
$ cargo rattle toolchain default dev
$ cargo rattle toolchain show
dev (default)
```

A folder pins its compiler with a `rattle-toolchain.toml`, in it or above it:

```toml
[toolchain]
channel = "a1"
url = "https://example.org/a1.tar.gz"   # optional; needs sha256
sha256 = "988fe8..."                    # optional
```

- **The default.** The first toolchain that you install by its name or from an archive becomes the default. One that
  `toolchain install` takes from a project's `rattle-toolchain.toml` does not: it is for the projects that name it.
  Neither does one installed with `--no-default`.
- **The order.** `--compiler`, then `+NAME`, then `$RATTLE_COMPILER`, then the nearest
  `rattle-toolchain.toml`, then the default. `show` says which one it was, and `which` prints
  the path of its `rattle`. A pinned toolchain that is missing is an error, never the default.
- **What uses it.** Every command that runs a compiler. With nothing chosen, it looks on `PATH`
  and in the folders of a downloaded package ([Start a program](#start-a-program)). A Bazel build
  does not use it: it uses the compiler that its module names.
- **`install` with no name** installs what the file pins: its `url` and `sha256` if the `url` is on this project's
  release page (for another address it downloads nothing and prints the command that would, with `--no-default`), or, for a
  channel that is a published version such as `0.1.0`, that version. A `url` with such
  a channel has to be a file of the release of the same tag (`.../releases/download/v0.1.0/...`),
  so that a version's name never stands for other files. A `url` may hold only letters, digits,
  `. _ ~ : / ? = + , @ -` and `%XX`, so that a printed command means the same in every shell. `install`,
  `update` and `list --available` are the only commands that download, so entering a folder
  with a pin fetches nothing; a pinned version that is missing says the command to run. With a
  `sha256` in the file, a toolchain of that name from another archive, or a linked one, is
  refused.
- **Published versions.** `install VERSION` reads the list of releases, takes the file for this
  system and processor (Linux or Windows, x86-64), and says what exists instead where there is
  none, as on a Mac or on ARM64. A version that is installed is not downloaded again and needs
  no network. `latest` is the newest version; `update` installs it if it is missing and makes it
  the default, and keeps the older ones until you `uninstall` them. The free disk is checked
  first: the download plus what it unpacks to, about 3.8 GB for the Linux package.
- **What is checked.** The size and the sha256 of a download first, before anything is unpacked.
  Then the archive (`.tar.gz`, `.tar.xz`, `.tar.bz2` or `.zip`, with or without one top folder)
  may hold only files and folders, at paths inside it, each once. A symbolic link to a file of the
  archive (the package has `std/NAME.rts -> NAME.rto`) is written as a copy, and any other link is
  refused. The toolchain appears whole or not at all: a download that stops, or a run that is
  killed, leaves nothing that counts, and two runs at the same time end with one whole toolchain.
  `--force` keeps the old one if the new one is refused. The `._NAME` entries that the `tar` of macOS adds are left out.
- **What the install script has unpacked.** A published version that is in `~/.rattle/versions/TAG` (or under
  `$RATTLE_HOME`) with a record `.rattle-toolchain.json` naming the sha256 of the release's archive is taken from
  there. Without that record, or with another sha256, it is downloaded.
- **Trust.** The list of releases comes over HTTPS from the project's site, and the files from
  GitHub with a `SHA256SUMS`; a file is used only if both give the same sha256, which protects
  you from a damaged, cut or swapped download and from one of the two places being wrong. Nothing
  is signed, so it does not protect you from someone who controls both places or the project's
  accounts, and a compiler runs with your rights: install one only from people you trust.
- **Where.** `~/.rattle/toolchains/NAME`, and the default in `~/.rattle/settings.toml`. The
  install scripts of the project's site use `~/.rattle/versions` and `~/.rattle/current` in the
  same folder, so both ways can be used side by side; each removes only its own.
- **Not there:** targets, components, `override set` (use the file) and `run` (use `which`).
  `link` makes a symbolic link, which Windows allows only in developer mode or to an
  administrator.

## Format

`cargo rattle fmt` lays out the `.rt` and `.rs` files of a package with `rattle_format`, as `cargo fmt` does for Rust:

```console
$ cargo rattle fmt                 # every source file of the package, in place
$ cargo rattle fmt src/main.rt     # only these files, or the files below these folders
$ cargo rattle fmt --check         # change nothing; print the files that would change; exit 1 if there is one
$ cargo rattle fmt --stdin         # text in on standard input, formatted text out (for an editor)
```

- **Which files.** With no path: `src/`, `tests/`, `examples/` and `benches/` of each crate in `Rattle.json`, and no other package, so
  not `vendor/` and not `target/`. With a path: that file (whatever its name), or the files below that folder, without a folder
  named `target`, `vendor` or `.git`. A link that leads out of the package (out of the folder, for a folder that you name) is not
  followed: it is named, and nothing is read or written through it. A link inside the package is followed, stays a link, and its
  file is formatted once.
- **Where `rattle_format` is.** Beside `rattle` in the compiler package, found as for `build` (`--compiler`, `$RATTLE_COMPILER`, a
  toolchain, and so on). In a checkout of this repository, where `bazel build //tools/format/cli:rattle_format` puts it
  (`rattle/bazel-bin/tools/format/cli`). The package of preview 1 does not have it, and `fmt` then says so and changes nothing.
- **Line ends are kept.** `rattle_format` gives a CRLF file mixed line ends, so it is never given one: `fmt` gives it the text with LF and
  puts the carriage returns back. A file that is CRLF throughout stays so, and a file that is LF throughout stays so. A file whose line
  ends are mixed (or that has a carriage return that ends no line) is not formatted: it is left as it is, named with a count of each kind,
  and the exit status is 1. Make its line ends alike, and it is formatted.
- **A file is never cut short.** The new text is written beside the file and moved over it, with the file's mode, so a file is the old
  one or the new one. A file that was changed by someone else while it was formatted is left alone, and named.
- **A file that does not parse** is left byte for byte, and the message names the file and the line (`error: src/main.rt: line 3:
  syntax error (...)`). The other files are still formatted, and the exit status is 1.
- **`--check`** lists, one on each line on standard output, the files that would change, and exits with 1 if there is one (or if a
  file cannot be formatted). **`--stdin`** takes no file: it prints the formatted text and nothing else; if the text cannot be
  formatted it prints nothing, names `<stdin>` and the line, and exits with 1; with `--check` it prints nothing and exits with 1
  if the text would change.
- What is proved of the formatter: any text that it returns has the tokens and comments of the input, in order and
  apart from commas, and the same syntax tree. That an item with a derive macro is left as it is written, that it ends
  without a refusal, and that a second run changes nothing is only tested
  ([its README](../../rattle/tools/format/README.md#big-ideas)).

## Fuzzing

```console
$ cargo rattle fuzz list
$ cargo rattle fuzz run TARGET [PATH...] [--runs N] [--max-total-time SECONDS] [--max-len N] [--seed N] [--timeout SECONDS] [--compiler DIR]
$ cargo rattle fuzz tmin TARGET FILE [--runs N] [--timeout SECONDS] [--compiler DIR]
```

As `cargo fuzz` does ([the book](https://rust-fuzz.github.io/book/cargo-fuzz.html)), a fuzz target is
`fuzz/fuzz_targets/NAME.rt` (`.rs` too) in the package that you are in. It is a whole program with a
`fn main` that reads one input from the file named by its first argument, and that panics, or
otherwise crashes, when the input shows a bug. It names the package's libraries by their crate names,
and it is built once, with the command of the doc tests (`rattle build --unproved`, against every
library crate of the package, with the compiler that `build` takes). No compiler is a refusal
(exit 1). `list` needs none.

```rust
// fuzz/fuzz_targets/parse.rt
fn main() {
    let path = std::env::args().nth(1).unwrap();
    let data = std::fs::read(path).unwrap();
    tiny::parse(&data); // may panic
}
```

`run` reads the inputs in `fuzz/corpus/NAME` (or starts from one empty input), runs each once, and
then runs inputs that it makes from them: it flips a bit, changes, inserts or deletes bytes, copies a
piece of the input to another place in it, splices the start of one input and the end of another,
or writes an interesting number (0, 1, 255, 65535, 2^31 - 1, ... as 1, 2, 4 or 8 bytes, in either
byte order). Each run is one process, with the input in a file and no standard input. It goes on until
`--runs` runs or `--max-total-time` seconds are over, or for ever, as `cargo fuzz` does, until a crash.
A PATH that is a file is run alone, as `cargo fuzz run TARGET FILE` does, to replay a crash; a PATH
that is a folder adds seed inputs.

A **crash** is a panic (a Rattle panic aborts with an illegal instruction: status 132, or -4 as a
signal, and the exception code 0xC000001D on Windows), any other signal (a stack overflow should be one: not tried),
any other Windows exception code (0xC0000000 and above),
or a run over `--timeout` seconds (default 10: a hang). The input is written to
`fuzz/artifacts/NAME/crash-SHA1` (`timeout-SHA1` for a hang), the program's last standard error is
shown, and the command prints how to replay and shrink it. The exit status is 101, as for the other
commands of this tool that fail a run. (`cargo fuzz` fails with status 1; the program
under test can also be run by hand: `target/rattle-fuzz/NAME/target.bin FILE`.) A program that
ends with some other status, such as 1 to refuse an input, did not crash.

`tmin` runs the crashing file once to see how it crashes (a panic, a hang, or a given signal), then
tries cutting out pieces of it, from halves down to single bytes, and then setting bytes to 0, and
keeps each change that crashes in the same way. It stops after `--runs` attempts (default 255, as
`cargo fuzz tmin`) and writes `fuzz/artifacts/NAME/minimized-from-SHA1` (SHA-1 of the original).
It refuses an input that does not crash.

**What is different from `cargo fuzz`:**

- **Black box.** The compiler has no coverage counters (checklist row `tool-coverage`), so nothing
  sees what code an input reached, and no input is kept for reaching new code. An input joins
  `fuzz/corpus/NAME` only when how the program ended (its status) together with the hash of its
  standard output has not been seen in the run, and not after 2000 inputs. A target that prints
  nothing keeps nearly nothing; one that prints something that depends on the input keeps the
  inputs that print something new. This is a much weaker guide than libFuzzer's, so expect to find
  shallow bugs (an input that is near a seed, or a number at a border), not a bug behind a four-byte
  checksum. A target can help by printing a short summary of what it did with the input.
- **One process for each input** (the cost of starting a process), where libFuzzer runs
  the target in a loop in one process. It is slow, and a crash is cleanly isolated.
- **`--seed N` makes a run repeatable** (the same inputs in the same order, for a target that gives
  the same answers). Without it, the seed comes from the clock and is printed.
- Options use `cargo fuzz`'s spelling where one exists, without libFuzzer's `-max_len=N` form after
  `--`: `--runs`, `--max-total-time`, `--max-len` (default 4096), `--seed`, `--timeout`.
- Not there: `init`, `add` (write `fuzz/fuzz_targets/NAME.rt` yourself), `cmin` (a corpus cannot be
  cut down to what covers the same code with no coverage), `coverage`, `fmt`, `--jobs`, sanitizers,
  dictionaries, `-fork`, and structured inputs (`Arbitrary`): the input is bytes.
- Nothing is proved. The target is built with `--unproved` and runs as an ordinary program with the
  rights of the user. `pack` leaves out `target/` but not `fuzz/`: delete `fuzz/artifacts` and
  `fuzz/corpus` before you pack if you do not want them in the archive.

## Tests

`tests/test_cargo_rattle.py` covers the paths that can fail quietly: packing a
manifest-authored and a synthesised package, the 32 MiB refusal, the name
rules, malformed archives, a missing manifest, a checksum mismatch, and
`proof-status` rendering. Run them with:

```console
$ python3 -m unittest discover -s tests -v
```

`tests/test_interfaces.py` holds what scripts and editors read: the exit statuses, the version, keys and
words of each JSON output, and what `Rattle.json`, `Rattle.lock.json` and `rattle-toolchain.toml` may hold.
A key that goes away, or gets another name or word, fails a test. A new key passes once the page that lists the keys
names it too (for `try`, the list in its test); only what `vendor` prints, which goes into `Rattle.json`, takes none. A key
that keeps its name and changes its meaning can pass every test, so don't do that.

`tests/test_kept.py` holds that what a release built still builds and does the same: `tests/fixtures/kept/` has
packages as they were when a release came out, and nobody edits them afterwards. Their manifests and lock files are read in
every run; with `RATTLE_COMPILER` set to a Linux compiler package they are also checked, built, tested and run.

`tests/test_test_command.py` covers `test`: the targets it picks, the filter, `--no-run`,
the summary line and the exit statuses, against a fake `run_bazel` that records its
calls (no test starts Bazel or the compiler).
`tests/test_fmt.py` covers `fmt` with a stand-in for `rattle_format`: which files, `--check`, `--stdin`, line ends, a file that does not parse, links, an
interrupted write and where the formatter is found. With $RATTLE_FORMAT_FOLDER set to a folder that holds a real `rattle_format`, its last class runs the real one.
`tests/test_against_cargo.py` compares a few random programs with what Cargo says of them: what is built and with which features,
and which versions `add`, `update` and `lock` end with. `tests/compare_features.py` and `tests/compare_versions.py` run the
same for as many seeds as you like. `tests/test_features.py` covers features in `Rattle.json` (defaults, optional dependencies, `dep:` and `pkg/feat` syntax, weak dependency features, union unification across packages, unknown-feature errors, `build`/`run`/`check`/`prove`/`test`, and `prove` reporting which features were proved).

`tests/test_build.py` covers `new`, `init`, `build`, `run`, `check` and `clean`: the files of a new package,
the names it refuses, the finding of the compiler, the command line of each step (Linux's and Windows's), the
order of crates, what makes a build fresh, a failed build and Ctrl+C, paths with spaces, commas and non-ASCII
letters, packages by path and by archive, and the status lines. The compiler is a stand-in (`run_compiler`),
so no test needs the real one; with `RATTLE_COMPILER` set to a Linux compiler package it also builds and runs
real programs.
`tests/test_interrupt.py` covers Ctrl+C in `doctor`, `bench` and `test --doc`: the word, the exit status, and that nothing is left running.
`tests/test_doc_tests.py` covers the doc tests: the fences, hidden lines, the wrapper, the names (also in
nested modules), each attribute and the refusals, and `test --doc` in a Bazel module, against a stand-in compiler (a shell
script); with `RATTLE_COMPILER` set to a compiler package it also builds and runs real examples.

`tests/test_bench.py` covers `bench`: finding the targets, the statistics (interval, outliers, change,
the words of the verdict), the saved samples, and the running against a stand-in compiler; with
`RATTLE_COMPILER` set it also builds and times a real program.

`tests/test_install.py` covers `install`, `install --list` and `uninstall`: the choice of the
program, the refusals that come before a build, `--force`, the record and its refusals, the
root, and that a failed build or a missing output changes nothing. A fake `run_bazel` answers
and blocks nothing else; the network is blocked.

`tests/test_toolchain.py` covers `toolchain`: the archives that are refused and that nothing is left of them, `--force`,
the order of the choice, the pin and its sha256, and links. Its compilers are stand-ins, and its downloads a fake.

`tests/test_toolchain_published.py` covers installing by version, `update` and `list --available` against a web server on this
computer that plays the site and GitHub: a wrong checksum or size, a download that stops, an archive with `../` or a link, an
unknown version, no network, a second run after an interrupted one, and two runs at the same time. Its archives are a few bytes.

`tests/test_fuzz.py` covers `fuzz`: each mutator, the shrinking and the loop as pure functions with fixed seeds, the
running against a stand-in compiler (a crash, a signal, a hang, `--seed`, the corpus, `tmin`, each refusal); with
`RATTLE_COMPILER` set it also finds and shrinks a real panic.
`tests/test_workspace.py` covers workspaces: the finding of members (paths, globs, `exclude`,
`default-members`), each refusal, the lock at the root and `--locked` for it, `-p`,
`--workspace` and `--exclude` for `tree` and `test`, `metadata`, `vendor` and `update`.

`tests/test_update.py` covers `update`: the bounds, yanked versions, what a version
requires, `--precise`, `--recursive` and `--dry-run`, and that a refusal writes nothing. The index
is a folder that each test fills.

`tests/test_config.py` covers `.rattle/config.toml`: which file wins, registries, aliases, and
that `--submit` is refused for another registry.
`tests/test_links_to_shares.py` covers links to another computer: on Windows a command stops at one before anything asks
what is there, each function by which Python asks the system about a path is judged first, your own links are followed, and
a link to a place on this computer changes nothing. The program is told that it runs on Windows, and a folder of this
computer stands for the other one, so the tests run on Linux.
`tests/test_remove.py` covers `remove`: both tables, the refusals (each leaves the file as it was), what is
needed by a package that stays, the three sources of that, `--dry-run`, and workspace members.
`tests/test_write_plain.py` covers how a command writes over a file of yours: what a full disk leaves of it, its
rights, its owner and its letters.

`tests/test_search.py` covers `search`: what matches and in which order, the display, the
cleaning of text, and both sources (a folder, and a `search.json` that a fake serves).

`tests/test_publish.py` covers `publish`, `yank` and `unyank`: each rule of the
index that an entry can break has a package that breaks it and is refused with the
validator's code (`license-form`, `name-reserved`, `url-host`, `requires-yanked`,
`zip-name-windows`, ...), a good package gives the exact line, and nothing reaches
`gh` or the network without `--submit` (both are replaced by fakes that record their
calls; no test opens a connection). `tests/test_metadata.py` covers `metadata`: each status, the format, the reading of
`requires`, and that no connection opens. `tests/test_lock.py` covers `lock`: what the file holds, a second run, each refused
requirement, `--offline`, every way that `--locked` can disagree, and `vendor --locked`. `tests/test_tree.py` covers `tree`: the drawing,
the `(*)` mark, a cycle, the leaf for a missing manifest, and both charsets. `tests/fixtures/` holds copies of the index's
first files (see `NOTE.txt` there).

## Status

v0.1.0. `add` takes a URL or a name from the index (`add NAME[@VERSION]`),
`update` moves entries to newer compatible versions, and `publish` and `yank`
make the index's entries.

`status` takes the same `--features`, `--all-features` and `--no-default-features` as `prove`: it says what stands for that set.
