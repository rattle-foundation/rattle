- Start date: 2026-12-29
- RFC PR: [#1125](https://github.com/rattle-foundation/rattle/pull/1125)
- Tracking issue: #91

# Summary

Let a proved Rattle program start another program and wait for it. The theorem about a compiled program speaks of one
process that runs one program, and the Linux model leaves `fork`, `vfork`, `execve`, `execveat`, `wait4` and `waitid`
out on purpose (`left_out` in `rattle/logic/linux/calls/src/Calls.antt`). This RFC proposes what a proved program may
claim about a process that it starts and what it cannot. The child has two phases. From `fork` until a successful
`execve` it runs the same checked code as the parent, as a copy with one thread, so everything in between is part of the
proof: the `execve` call carries exactly the arguments, the environment, the directory and the three streams the parent
asked for, and a failure before `execve` comes back through the pipe the parent holds. After `execve` succeeds the child
is arbitrary: the proof claims only the facts the loaded program's image carries (the `NextProgram` the model computes)
and the exit status `wait4` reports. It may claim nothing about what the arbitrary program does.

# Motivation

Rattle can build programs that start other programs only with `--unproved`. `std::process::Command::status` exists in
`rattle/library/std/src/process/launch.rt`, over the `unproved` modules `process/spawn.rt` and `os/unproved.rt`, and a
proved build refuses it. A port of a real program that runs a command (a compiler driver, a test runner, a shell tool)
cannot be proved today.

The hole is not only missing rows in the syscall table. The refinement theorem in
`rattle/compiler/backend/refinement/linux/` relates one process that runs one program to the MIR program that was
checked. After `fork` there are two processes, and after `execve` one of them runs a different program that was not
checked and may do anything Linux allows. Without saying what the parent may still assume, adding the calls would
either prove too much (about the child) or prove nothing (an axiom that hides the child).

The two phases also fix what the proof of `Command` covers. Between `fork` and a successful `execve` the child runs
`run_child` in `rattle/library/std/src/process/spawn.rt`: it resets `SIGPIPE` and the blocked-signal mask, joins the
streams with `dup2` or `fcntl`, changes the directory, marks every other descriptor close-on-exec, and tries the
candidate paths. That code is the checked program's own, and it is only covered if the child's steps from `fork` on are
related to the MIR program, as a copy with one thread. If the child were foreign from `fork` on, the contract could not
say that the arguments, the directory and the streams are the ones asked for, nor that a failure before `execve` comes
back through the pipe, because an arbitrary child might have done anything first. So the phase boundary sits at the
successful `execve`, not at the `fork`.

The issue asks for a note first, discussed before any proof is written. This is that note.

# Guide-level explanation

A program starts a command and looks at its exit status:

```rattle
use std::process::Command;

fn main() -> u8 {
    let status = Command::new("/bin/true").status().unwrap();
    if status.success() { 0 } else { 1 }
}
```

With the design here, a proved build of this program can claim:

- on `Ok(status)` where `status` says **exited with code y**: the full claim. Linux created a child process of this
  one, and from `fork` on the child ran the checked program's own `run_child` as a copy with one thread. In it `execve`
  was called with the argument list and the environment the builder produced from the program name, arguments,
  environment changes and clear flag, and it succeeded on a file whose bytes are the image loaded
  (`NextProgram.file`). The loaded `NextProgram.args` and `NextProgram.env` are the model's reading of that call (see
  `Execve/Call.antt`): equal to the builder's lists, except that a `#!` file is loaded with its interpreter and the
  script's name before the script's own arguments. The working directory is the one asked for, and the three standard
  streams are the configured ones (parent's, `/dev/null`, or the pipe the parent holds); no other descriptor that the
  parent had open is open in the child, once `close_range` succeeds or every descriptor the parent held at 4096 or
  above was already close-on-exec (the fallback in `spawn.rt` marks only 3 through 4095 and ignores each `fcntl`
  error, so an implementation change is what lets the claim drop that proviso). The code `y` is what `wait4` returned,
  and `success()` is true exactly when `y` is 0. That this `execve` really happened follows from the code alone: up to
  a successful `execve` the child runs `run_child`, and that code ends with a code only after it has written an error
  number through the pipe — so a child that exited with a code and left no number in the pipe ran `execve`;
- on `Ok(status)` where `status` says **ended by signal s**: the weaker claim, because `wait4` does not say when the
  signal came: either the program ran and the signal ended it, or the signal came before `execve` while the child was
  still in the checked `run_child`, before it wrote a number, or `execve` itself failed after it had let go of the old
  program and Linux ended the child with `SIGSEGV` before the new program ever ran. No observation of this call tells
  the cases apart (open question 6 holds the proposed answer and why a marker written before `execve` would not close
  the gap);
- on `Err(error)`: the call failed before a child was left behind, or the child failed before a successful `execve` and
  wrote the error number through the pipe `run_child` writes it to, and was reaped first. `error` is the error that
  Linux gave, for example `NotFound` for a path that does not exist, or `InvalidInput` for an argument with a zero byte,
  which `Command::check` refuses before `fork`. Because the steps between `fork` and `execve` are the checked program's
  own, the contract can say that the error it reports is the one the child met, and not some other failure. An `Err` is
  not a proof that the program did not run: when this process ignores `SIGCHLD` or sets `SA_NOCLDWAIT` — a disposition
  a program takes over from whoever starts it — every `wait4` answers `ECHILD`, the child ran to its end and its code
  is lost.

What it cannot claim:

- what the child does after a successful `execve`. It may write to files or descriptors that the parent handed it, send
  signals, read anything it can read, or run forever. A parent that calls `status()` without a timeout may wait forever;
  its contract is partial (`#[partial]`) and promises nothing about termination;
- that the child is the same program as some separately proved Rattle build. A proof of a program does not transfer to a
  copy of it started as a child unless a later RFC composes the two proofs;
- that the path still names the same file later, or that a name looked up in `PATH` resolves to any particular file
  before `execve` does. The claim is about what the kernel loaded at `execve`;
- anything about credentials, resource limits, namespaces, controlling terminals, or descriptors inherited from
  foreign code that the parent did not open;
- that no other process writes this process's memory. Linux lets a process of the same user write another's memory,
  through `ptrace` or `/proc/PID/mem`, depending on the system's settings (on Linux, `kernel.yama.ptrace_scope` and the
  dumpable flag). The model does not rule this out, so it is one of the assumptions the verdict carries, named beside
  the others: no other process of the same user attaches to or reads or writes this process's memory while it runs.
  Without it, the model's claim that the parent's memory is unaffected by a child would not hold either;
- `vfork` or `execveat`. The first step models `fork`, `execve` and `wait4`; `vfork` shares the parent's address
  space, which the one-process memory model is not ready for, and `execveat` adds directory-descriptor lookup.

# Reference-level explanation

## What already exists in the model

The x86-64 Linux user model already describes the calls themselves:

- `x86-model/x86-user/antt/X86User/Linux/Fork.antt`: `clone`, `fork` and `vfork`, child creation, descriptor copying
  and the notices `forked` and `childVisible`;
- `X86User/Linux/Execve/Call.antt`, `Loaded.antt`, `Stack.antt`: reading the path, arguments and environment,
  loading the ELF file and auxiliary vector, the new stack, and the `execDone` notice with `ExitStatus.replaced`;
- `X86User/Linux/Wait.antt` and `X86User/Linux/Children.antt`: `wait4` and `waitid` requests, the `KnownChild` list,
  exit status words, and the `finished` notice;
- `X86User/Linux/Interface.antt`: `NextProgram` (path, file, interpreter, `auxv`, `args`, `env`, blocked signals,
  descriptors), `ExitStatus` (`exited`, `killed`, `replaced`), and the world actions.

What is missing is not the description of a call, but its place in the theorem. `left_out` lists
`[fork, vfork, execve, execveat]` under "The theorem is about one process that runs one program" and
`[wait4, waitid]` under "A program starts no child". The compiler's built-ins do not include them. The proof connects
the checked MIR program to one process's execution; there is no relation between a parent's execution and a child's.

## One parent, a checked child until `execve`, an arbitrary one after

The theorem is extended to a process family with two phases:

- The parent is the process the theorem is about, with its threads, memory, descriptors and the Linux state the model
  already tracks.
- A child made by `fork` is a new entry in a process table, with a copy of the parent's address space and descriptors as
  `Fork.antt` already computes. From the `fork` until a successful `execve` in that child, its steps are related to the
  MIR program that was checked: the child is the same program as a copy with one thread, and `run_child` is covered code.
  The calls it makes in between are model rows, not `left_out`: `fork`, `execve`, `rt_sigaction`, `rt_sigprocmask` (the
  two that `std` makes, plus the rows the compiler already has), `dup2`/`fcntl` with `F_SETFD`, `chdir`, `close_range`,
  `write`, `exit_group` and `read`, each with the contract of the shape `spawn.rt` passes. A `fork` is one atomic step:
  one child becomes visible, with the calling thread alone and the state `Fork.antt` permits, and the model demands
  nothing about the other threads of the parent. They may keep running while the copy is made: `askClone` records the
  descriptor table, `cloneProcess` takes the signal actions and `forkCopy` admits the child (`Fork.antt`), so the
  descriptor copy and the memory copy are not one instant. Another thread can close a descriptor and set a flag in
  private memory between them, and the child can have the descriptor and see the flag set; no single snapshot of the
  parent has that pair. The model tests keep that case, as an interleaving to account for, not a timing result from a
  machine.
- After a successful `execve` the child's state is the `NextProgram` that `Execve/Call.antt` computes from the file and
  the tables the parent passed, and its steps are not related to any MIR program. Each step is a world transition: the
  child may perform any action Linux permits, with the effects on shared kernel objects (pipes, open file descriptions
  and offsets, files, process table and exit statuses) that Linux defines. The parent cannot observe the child's memory
  or registers. This keeps the child's behavior an over-approximation, never an assumption that it does what the parent
  expects. `Command::new("/bin/sh")` is the common case, and the design accepts arbitrary programs from the start rather
  than composing two Rattle proofs; composition of two proved programs is a later RFC.
- `fork` returns the child's pid in the parent and 0 in the child's step; `execve` in a child replaces that child's
  image with the loaded program or returns an error to it; `wait4` observes a child's termination status from the
  process table, leaves the child unreaped until collected, and reports the same errors as Linux (`ECHILD`,
  `EINTR`, `EINVAL`, and the rest) as `Wait.antt` already states. `wait4` alone is the first step; `waitid` and `vfork`
  come after `status` is proved.

The parent's own memory is unaffected by what a child does after `fork`: in the model the child has copies of the
parent's mappings, not shared writable pages (the kernel's copy-on-write is invisible except through shared file
descriptors and memory that the program itself asked to be shared). Shared descriptors and files are the place where a
child's effects reach the parent, and the existing io/file contracts already talk about those. This holds only under
the assumption named above: no other process of the same user attaches to or writes this process's memory through
`ptrace` or `/proc/PID/mem`. The model does not rule that out; it is a stated assumption of the verdict, not a modeled
fact.

## Contract of `Command::status`

In words, for `Command::status(&mut self) -> io::Result<ExitStatus>`:

- `Ok(status)` with `status` = `exited y`: a child of the caller exists (or existed and was collected by this call)
  that was created by `fork` from this process; in it `execve` was called with the argument list and the environment
  the builder produced, and it succeeded on a file whose bytes are the image loaded (`NextProgram.file`);
  `NextProgram.args` and `NextProgram.env` are the model's reading of that call, equal to the builder's lists except
  that a `#!` file loads with its interpreter and the script's name before the script's own arguments
  (`Execve/Call.antt`); the working directory is the one asked for; the standard streams are the configured ones
  (parent's, `/dev/null`, or the pipe the parent holds), and `NextProgram.descriptors` is exactly the three streams
  once `close_range` succeeds or every descriptor of the parent at 4096 or above was already close-on-exec (the
  `spawn.rt` fallback marks only 3 through 4095). `y` is the code in the word `wait4` returned in the status buffer,
  and the pipe carried no error number. The success of this `execve` follows from those two facts alone: the covered
  `run_child` gives a child an exit code only after it wrote an error number, so an exit code and no number means the
  child got past `execve`. This needs the change to `fail` named in "Changes in `std` and the model";
- `Ok(status)` with `status` = `killed s`: either the facts of the bullet above (the program ran and the signal ended
  it), or the signal came to the child in its `run_child` steps before `execve`, before it wrote a number, or `execve`
  itself failed after it had let go of the old program — Linux then ends the child with `SIGSEGV` and the program never
  ran (`fails` in `Execve/Call.antt`). No observation of this call tells the cases apart, so the claim keeps the "or";
- A stopped or continued event is not reported, because the call passes no `WUNTRACED` or `WCONTINUED`.
- `Err(error)`: either `Command::check` refused the builder (a zero byte in the program, argument, environment value or
  directory, or a missing program argument) before any system call; or the setup before `fork` failed, for example
  `pipe2` for the error pipe; or `fork` failed and no child was made; or the child failed between `fork` and `execve`
  (described by the pipe the implementation uses), in which case the child was waited for and reaped. A `wait4` of this
  call can also answer `ECHILD`: the child was already collected elsewhere — a wait answers for the whole process and
  the implementation reaps its own child, so that one is the report of a lost race — or this process ignores `SIGCHLD`
  or sets `SA_NOCLDWAIT`, a disposition a program takes over from whoever starts it, and then every `wait4` answers
  `ECHILD` and the kernel takes the child the moment it ends (the model holds both halves: `Sigaction-initial` in
  `State.antt` starts a program with an ignored signal, and `forgetIfDeclined` in `Children.antt` forgets the child on
  `SIG_IGN` or `SA_NOCLDWAIT`). Neither case leaves a child running — a `wait4` answers only once the child has ended —
  but on the second the program ran to its end and its status is lost, so `Err` cannot be read as "the program did not
  run": a caller that retries on `Err` could run it twice. No child is left running by a failed `status`: the errors
  before `fork` make none, and a child that ends is either reaped or, with `SIGCHLD` ignored, taken by the kernel.
- Partial: if the child does not end, `status` waits and does not return.

`spawn` and `output` get contracts in the same style in a later step: `spawn` returns on `Ok` the same child facts and
the owned pipe ends, without waiting; `output` reads both pipes to end of file while the child runs, so its contract
must also describe the bytes read and must not promise termination. Starting with `status` keeps the first contract to
one call path.

## Changes in `std` and the model

1. `x86-model`: add oracle tests for `fork`, `execve` and `wait4` rows in the existing x86-user test pattern
   (and `x86-oracle.yml` where hardware is needed), including error paths, `ECHILD`, stopped/continued flags that the
   step chooses not to use, a child that writes to an inherited pipe before exiting, and the interleaving where another
   thread closes a descriptor and sets a flag in private memory between the descriptor copy and the memory copy, so the
   child can have the descriptor and see the flag set. `vfork` and `execveat` stay out of scope.
2. `rattle/logic/linux/calls/src/Calls.antt`: remove `fork`, `execve`, `wait4` from
   `left_out`, and add the rows `run_child` needs between `fork` and a successful `execve` — `rt_sigaction` (today in
   the runtime group), `rt_sigprocmask` (only the blocking form exists), `dup2`, `fcntl` with `F_SETFD`, `chdir`,
   `close_range`, `write`, `read`, `exit_group` — each with a contract matching the argument and buffer shapes that
   `spawn.rt` passes. `Sysno.fork`, `Sysno.execve`, `Sysno.wait4` already exist in `Sysno`; no new number is invented.
3. Refinement (`rattle/compiler/backend/refinement/linux/`): extend the executable theorem from one process to a
   process family with the two phases above, so that a proved program's calls to these syscalls go through the model
   instead of `left_out`, and the child's steps up to a successful `execve` are related to the same checked MIR program
   as a copy with one thread. The verdict names the new model rows among its assumptions, and the ptrace assumption, as
   `rattle/docs/THREAT_MODEL.md` asks of every foreign call.
4. `std::process`: move `spawn.rt` and `launch.rt` out of the `unproved` module list when `status` is proved, or add a
   proved twin beside the unproved one while the rest of the API stays unproved. Their contracts say the facts above and
   nothing more. Two implementation changes are asked for. The descriptor cleanup in `run_child` should mark every
   descriptor of the parent close-on-exec, not 3 through 4095, so that the contract holds without the proviso; until
   then the contract carries it. And `fail` in `spawn.rt` ends the child with `exit_group_at_once(127)` whatever the
   write of the error number answered; when the write did not go through it should end itself with a signal instead:
   an exit code is what carries the proof that `execve` succeeded, so a child that exits with 127 and no number in the
   pipe would make the `exited` claim false — with a signal it falls into the `killed` case, which already carries the
   "or".
5. Tests: a small proved program that calls `Command::status` on a program that exits 0 and one that exits 7, checking
   the status; a program whose contract is false (for example claims `success()` is true for `/bin/false`) must be
   refused; a test that a child writing to a pipe is observed by the parent; `rattle/docs/THREAT_MODEL.md` and
   `rattle/docs/` updated with what a proved spawn covers.

# Soundness and the trusted base

Adding `fork`, `execve` and `wait4` to the model adds foreign code to the trusted base, as every syscall row does. The
change cannot make a false proof pass only if:

- the model's rows are conservative: every behavior that Linux allows the child after a successful `execve` is a
  permitted world transition, and the status values `wait4` may return are exactly those Linux may return for that
  child;
- the child's steps between `fork` and a successful `execve` are related to the checked MIR program, as a copy with one
  thread: up to a successful `execve` its steps are those of the checked program, with that program's contracts, and no
  row assumes anything more of them — neither that it is arbitrary code, nor any promise beyond its own; the phase ends
  where the code stops being the checked program's;
- after a successful `execve` no step of the parent's execution assumes the child runs proved code, terminates, or keeps
  any promise. A contract that only mentions the parent's memory, its descriptors, and the `ExitStatus` value keeps its
  meaning under any child behavior, with the ptrace assumption named above;
- the refinement theorem relates the parent to the same MIR program it proved before, with the new syscall calls
  answered by the model, not by an axiom that says the call succeeded;
- the oracle tests compare the new rows with real Linux on the same inputs, and a planted wrong row (for example a
  status word with the wrong byte, or a child that keeps a descriptor that `execve` should close) turns a test red.

The new trusted parts are the `x86-model` rows and the child abstraction in the refinement proof. Both are model code
with proofs and tests; no change is made to the AnTT kernel or to the compiler's trusted checker.

# Drawbacks

- The process family makes the refinement theorem larger. It has to carry a process table, shared kernel objects and
  the child abstraction, which is more proof work than a syscall row usually is.
- `Command::status` remains partial and can block forever; a proved program that wants a bound needs timeouts, which
  this RFC does not provide.
- Keeping `vfork`, `execveat` and `waitid` out of the first step means some Rust code still cannot be proved. That is
  deliberate: the first contract should be one that can be finished and tested.

# Alternatives

| Design | Why not |
|---|---|
| Do nothing | `Command::status` stays unproved; programs that start others cannot be proved. |
| Add the syscalls with an axiom that the child is benign | Proves something false: a child can write any shared file or never end. |
| Keep one process, model only `posix_spawn` | Linux's `posix_spawn` is implemented with `fork`/`clone` and `execve`; the model would still need the child, just hidden behind another name. |
| Model the child as an externally specified program with a contract | Useful later for composition of two proved programs, but it cannot cover `Command::new("/bin/sh")`, which is the common case. |
| Prove only `execve` by replacing the current process (`ExitStatus.replaced`), no child | `execve` replaces the program and never returns, so a caller cannot read the exit status; `status` needs a child. |

# Prior art

- Rust `std::process::Command` is the API being ported. Its documentation already draws the line this RFC draws: the
  caller gets a child handle and an exit status, not a promise about what the child does. Its Unix implementation uses
  `fork` and `execvp`, and then `waitpid`; `spawn.rt` follows that shape, with close-on-exec set on all descriptors.
- Linux man pages (`fork(2)`, `execve(2)`, `wait4(2)`, `waitid(2)`) are the reference for the calls' error cases and
  the status word that `Wait.antt` already models.
- Worked kernel refinement proofs (for example seL4-style specifications) model the kernel's process operations but do
  not relate a verified user program to an arbitrary child executable; the question of what a parent may claim about a
  foreign child is the part this RFC has to settle, not borrow.

# Unresolved questions

Proposed answers from the discussion of the first draft (AlxcBTW, 2026-12-29, and this draft). They stay open questions
until the discussion that accepts the RFC settles them:

1. Arbitrary programs from the start, not the composition of two Rattle proofs: `Command::new("/bin/sh")` is the common
   case. Composition stays a later RFC.
2. The `fork` is one atomic step: one child becomes visible, with the calling thread alone and the state `Fork.antt`
   permits; no demand on the other threads of the parent, which may keep running while the copy is made.
3. `wait4` alone in the first step; `waitid` after `status` is proved.
4. Where the new model rows' oracle tests live — the existing `x86-user` test lists or a new process test folder — is
   still open, and the implementer's call once the rows exist.
5. `spawn` and `output` come after `status` is done and the process family is shown to hold.
6. (Third draft added this question; the answer below is AlxcBTW's proposal, in the discussion after the fourth
   draft.) Let the claim depend on the status, and the question shrinks. `Ok(exited y)` keeps the full claim,
   `success()` with it — that is what nearly every caller asks for — because the covered `run_child` gives a child an
   exit code only after it wrote the error number (airtight with the change to `fail` named in "Changes in `std` and
   the model"), so an exit code and a pipe without a number means `execve` succeeded. Only `Ok(killed s)` keeps an
   "or": the program ran and the signal ended it, or the signal came before `execve`, or — saadfikri measured on
   30 December, and the model has as `fails` in `Execve/Call.antt` — `execve` failed so late that it cannot report any
   more and Linux ends the child with `SIGSEGV`, so the program never ran. The "or" is therefore wider than the
   question first held: a killed status cannot even say whether the program ran. A marker written before `execve`
   would not close the gap — the signal can come between the marker and the call — so this way is neither of the two
   options the question first offered. It stands as proposed until the discussion that accepts the RFC decides.

# Revisions

- 2026-12-29: first draft.
- 2026-12-29: second draft, after AlxcBTW's read: the child is checked code from `fork` to a successful `execve` and
  arbitrary after it (the phase boundary moved to the `execve`, the rows `run_child` needs are listed), and the
  ptrace/`/proc/PID/mem` question is settled as a named assumption of the verdict rather than something the model
  rules out. The five open questions are settled, except where the tests live.
- 2026-12-29: third draft, after coderabbit's read: the `status` claim says the child exited with a code, 0 or not, or
  a signal ended it, and `success()` is true only for an exit with 0; the question whether a child a signal ends before
  `execve` can be told from one that ran it is added as open question 6; the settled questions are marked as this
  draft's decisions, open to the discussion that accepts the RFC.
- 2026-12-29: fourth draft, after coderabbit's other notes and AlxcBTW's second read: the loaded lists are what the
  model computes from the builder's `execve` call, with the `#!` interpreter named; the descriptor claim carries the
  `close_range` fallback proviso and asks for the small implementation change that removes it; the `Err` list covers
  setup before `fork` and a `wait4` answering `ECHILD`; the soundness bullet says what the covered phase of the child
  is, not only what no row assumes; the answers above are called proposed, not settled.
- 2026-12-30: fifth draft, after AlxcBTW's answer to open question 6: `Ok` splits by the status — `exited y` keeps
  the full claim, because the covered `run_child` gives an exit code only after writing the error number, and
  `success()` with it; only `killed s` carries the "or" (the signal ended the program, or came before `execve`); the
  second implementation change, that `fail` ends with a signal when the write did not go through, is named beside the
  descriptor one.
- 2026-12-30: sixth draft, after saadfikri's review and measurements: `ECHILD` is not only a lost race — a process
  that ignores `SIGCHLD` or sets `SA_NOCLDWAIT` gets it from every `wait4`, the child ran to its end and its code is
  lost, so `Err` is not a proof that the program did not run (the model has both halves, `Sigaction-initial` and
  `forgetIfDeclined`); and `killed s` gains its third case, a late `execve` failure that Linux ends with `SIGSEGV`
  (`fails`), which the program never ran. The guide, the contract and open question 6 carry both.
- 2026-12-31: seventh draft, after oxura's read of the model and AlxcBTW's answer: the fork step promises no one
  instant at which the parent was copied — one child becomes visible, with the calling thread alone and the state
  `Fork.antt` permits, and the other threads may keep running; oxura's interleaving (a descriptor closed and a flag
  set between the two copies) is named, and the oracle tests keep it.
