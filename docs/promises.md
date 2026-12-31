# What Rattle 0.1 promises

Rattle is a programming language that proves your code does what you say it does. Version 0.1 is our first stable release for trying Rattle on real projects. It isn't audited and has known holes, so don't put it in front of anything critical yet. This page says what you can count on and what you can't.

## What `Proved` means

When `cargo rattle prove` says `Proved`, your contracts hold of your program's MIR, the compiler's last form of your code before machine code, and no run of that MIR has undefined behavior. A second theorem, proved once about the source of our compiler, says that an executable with a verdict does only what its MIR allows, on a model of x86-64 and Linux.

For a program on x86-64 Linux, that verdict is about the executable `target/prove/bin/NAME` that `prove` writes. It is not about one that you build from the same source with `cargo rattle build` or `run`, and not about a program for Windows. On Windows, `prove` checks the program for x86-64 Linux, so its `Proved` says nothing about the `.exe`.

Both rest on parts that are not proved: AnTT, our proof checker; the front end that turns your source into MIR, which is known to compile some programs wrongly with no error; the definitions, the standard library's contracts among them; the models of the processor and of Linux; and the `rattle` executable that you run. The [threat model](../rattle/docs/THREAT_MODEL.md) lists all of them and the known holes.

Read your contracts and specifications. A weak contract is proved as readily as a strong one.

## What is not proved

- Time, memory use, side channels, and what ends up on disk.
- That your program gets anywhere. It may run out of stack, heap or threads and abort.
- Anything built without a verdict, as `cargo rattle build`, `run` and `test` do. Such a build tests many bounds at run time and panics, but not every precondition: whether a slot is full (`Slot::get`, `take` and `clear`, `slot::values`, `Slots::at` and `take`) and what a Linux call asks by `may_pass` are not tested, and there even safe code can corrupt memory.
- Foreign code. `cargo rattle prove` refuses a program that calls it. A Bazel build takes each foreign contract as true without proof, and one false contract voids every guarantee.
- What the compiler makes for Windows, macOS, ARM64 and WebAssembly, and anything that runs on a GPU.
- Most of the libraries in [`stack/`](../stack/README.md). [A few parts](production.md#what-is-proved-and-who-checked-it) have proofs about their source. The rest is tested.

We do not defend against hostile source, dependencies or build files, or an attacker on the build machine. Don't prove or build code from somebody you don't trust on a machine that matters.

## Systems

| System | What you get |
|---|---|
| Linux x86-64 with AVX2 | Build, run, test and prove. Proofs reach the executable, on a model that assumes a kernel that behaves as Linux 6.18 intends |
| Windows x86-64 | A [preview](../rattle/docs/windows.md). Programs build, run and can be tested, with run-time checks. With the proof kit, a separate optional download, `cargo rattle prove` [proves the program for x86-64 Linux](../rattle/docs/windows.md#cargo-rattle-prove-on-windows). No proof covers the `.exe` |
| macOS on Apple silicon | A [preview](../rattle/docs/macos.md), on macOS 15 or later. Programs build, run and can be tested. Nothing is proved there, and no proof covers a Mac executable. C code can call a Rattle function through a pointer, not by its name |

We ship no compiler package for any other system. The [platform table](../README.md#platform-support) says what is being worked on.

## From one release to the next

Code that builds with 0.1.0 builds with every later 0.1.x, unless a false proof, a wrong compilation or a security fault can only be fixed by refusing it. 0.2 may change anything, and its release notes will name each break and what to write instead. Pin your version, and build and prove again after you move.

Three more things hold within 0.1.x:

- **Proofs may need work after an update.** Your code still builds, but a proof that passes today can stop passing, since a tactic, a lemma or a stronger contract may change what is left to prove. The release notes name the cases that we know of.
- **The standard library's contracts don't get weaker.** A later 0.1.x may promise more of a function, but not less, unless the contract was wrong.
- **Commands and their JSON stay.** The commands and options of `cargo rattle` keep their names and meaning, and so do the fields of its JSON output. New ones may be added, so a script should ignore a field that it doesn't know. The text for people may change at any time.

A fault that makes `Proved` false, compiles a program wrongly or breaks security comes before all three.

The roadmap's [goal for 1.0](../ROADMAP.md#later-a-language-others-can-depend-on) is that code which builds with 1.0 builds with every later 1.x. It is a goal for a release that does not exist yet.

## Security faults

A false `Proved`, or an executable that breaks a proved property, is a security fault. Report it in private, through a [security advisory](https://github.com/rattle-foundation/rattle/security/advisories/new) or the address in [SECURITY.md](../SECURITY.md). We try to reply within a week. Fixes go into the newest release, and we don't promise a time for them. Fixed faults are [published as advisories](https://github.com/rattle-foundation/rattle/security/advisories).

Before you use Rattle for real work, read [what we would use it for today](production.md#would-we-use-it).
