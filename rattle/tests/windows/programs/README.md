# The example programs, run on Windows

`tests/programs` and `tests/library` have 480 programs that Bazel runs on Linux (`program_test`): each ends with a status and
prints an expected output. This folder builds each of them for Windows, runs it on a Windows machine and compares the status and
the output with the same ones that the test asks of it. [`../std`](../std/README.md) does the same for the 62 programs of
`library/std/tests`, and this folder uses its `run.ps1` and `compare.py`.

    # on Linux: COMPILER is a `rattle`, LINKER the program `link_windows`, RATTLE the folder rattle/ of the repository
    python3 build.py COMPILER LINKER RATTLE out
    # on Windows, with `out` copied over (only exe, inputs and manifest.json are needed, and a folder `cwd` that has one file):
    powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 out > results.txt
    # anywhere with Python 3:
    python3 ../std/compare.py out/manifest.json results.txt RATTLE differences.py

A second run in the same `out` builds again each crate and program whose compiler, linker, words, source folder or crate below it
changed, and removes the old file of one that no longer builds (`REBUILD=1` builds all of them). `python3
../std/test_programs_build.py` checks this.

`build.py --linux` builds and runs the same programs for Linux, the way `program_test` does (`ulimit -s 8192`, the scratch folder or
the test's `arguments` as arguments, its `input` and `variables`), and writes `out/linux.results`. Compare that with
`../std/compare.py out/manifest.json out/linux.results RATTLE` (no fourth argument): a program that gives there what its test says,
and not on Windows, differs by Windows and not by a mistake of this harness. The last such run that this page records, on `main`
54f640de4, gave what their tests say for all 423 programs that it ran then.

## How it works

- `list.py` reads the BUILD.bazel files (parsing them, not running them, and reading the list comprehensions that make some
  programs) and writes each `program_test` with its status, `output`, `input`, `arguments`, `variables`, `ulimits` and `signal`, and
  the crates that it needs: every `rattle_library` below it, with its root, `deps` and its `crate_edition`, `crate_features`,
  `crate_env` and `debug_assertions`. A program `name.v3` is the crate `name`, as in Bazel.
- `build.py` builds each crate once, in order: `std` for Windows and the others as they are, as `../build_check.sh` does for the
  standard library (`bump`, `arena` and the crates of the tests included). Then it builds each program with `--baseline`, as
  `../std/build.sh` does, 12 at a time, and links it with `link_windows link --unproved --target x86_64-windows`. A `genrule` that
  makes an `input` or `output` (`programs/quadratic/solve`) is run by its own `cmd`. The expected outputs are copied to
  `out/inputs`, so that `compare.py` needs nothing but the manifest.
- `../std/run.ps1` runs every `.exe` with a limit of 60 seconds. It reads three more fields of the manifest than for `std`:
  `arguments` (a list, instead of the scratch folder), `variables` (set in the process's environment) and `input_file`.
- `../std/compare.py` takes the fourth argument `differences.py`: `STATUS` (a panic ends with SIGILL, 132, on Linux, and with
  `STATUS_ILLEGAL_INSTRUCTION` here: 0xC000001D; an overflow, 133, is `STATUS_BREAKPOINT`), `DIFFERENT` (what a program prints
  instead) and `KNOWN` (a program that fails on Windows, with why and how). A program in `KNOWN` that fails with another exit status
  or other output than the recorded one is an error, and so is one that passes, so that the list hides no new fault and does not
  outlive the gap.
- Not run: a program with `skip` in the manifest, with the reason. They are counted apart.

`ulimit -s` and `-n` have no Windows equivalent (see `../std`); two programs ask for `-s 512` or `-s 1024` and pass without it.
`ulimit -v 1000000` (`library/io/many_readers`) is a limit on committed memory, as in `../std`.

## What is not run

| Programs | Why |
|---|---|
| `library/formatting/failed_impl`, `failed_print`, `forms/two_views`, `io/extensions`, `paths/long`, `paths`, `owners`, `shared`, `tree`, `listing`, `every_short_path`, `own_path`, `process/variables`, `programs/cloned_values`, `derived_clones`, `derived_sizes`, `linux/affinity`, `others`, `unclaimed` (19) | Their source says `#![targets("x86_64-linux")]`: the author made them for Linux (paths with `/`, `/dev/null`, the shared-library suffix, raw Linux system calls with Linux's numbers). `build.py` reads that line, so a program that gains a Windows target runs by itself. |
| `programs/assuming`, `assuming.o3` (2) | They link C and Rust code (`cc_deps`, `rust_deps`): this harness has no C toolchain on the build machine for Windows. |
| `programs/dropping/app` (1) | Its test names `cc_deps` and `rust_deps`, both empty, and `build.py` leaves out each test that names one. |
| `library/threads_dialect/naming` (1) | It reads `/proc/thread-self/comm`, the name that Linux keeps of a thread. |
| `programs/linux/signals` (1) | The test sends the program SIGTERM when it has printed something. Windows has no signal to send (`std::signal` on Windows is another change). |

## Result

On the test machine (Windows Server 2025) on 30 December 2026, with the compiler, `link_windows`,
`library/` and tests of what became 0.1.0: 453 programs built and ran, each gave the same status and output in every run (6 runs of those that
differ), and 23 are not run. All are as they should be or as `KNOWN` records, but `library/net/options`: that machine has no route
for multicast to the loopback, and the same program built by `rustc` fails there the same way (error 10051).
`tests/programs/yielding`, `list_facts`, `vec_keys` and `dropping/app` came after this run, so they are not in these counts:
a run now builds 456 programs, and leaves out `dropping/app`.

## What differs on Windows

`DIFFERENT`: `library/net/options` prints a time to live of 128 where Linux prints 64: the default of the system. (The multicast part
of the same test needs a route for multicast on the machine. If it fails, look at the network of the machine first.)

`KNOWN` (each line says why in `differences.py`):

| Program | Category | What |
|---|---|---|
| `programs/linux/options` | by design | `reuseport` is `ENOPROTOOPT`, and the raw options show Windows' own defaults and limits |
| `programs/linux/tcp` | by design and missing | raw `tcp_info`, `quickack`, `user_timeout`, `rto_*` are `ENOPROTOOPT` (`os/windows/net/options.rt`); `ioctl_tiocoutq` and `prctl_set_name`/`get_name` are not written and answer `ENOSYS` |
| `library/io/vectored` | by design | `read_vectored` of a pipe stops after the first buffer that gave bytes (documented in `os/windows/files/vectored.rt`) |
| `library/net/sockets` | by design | a write to an `AF_UNIX` socket whose peer is closed: Linux says `EPIPE` at once, Winsock takes the first write and says `ECONNRESET` to the next (documented in `os/windows/net/pair.rt`); the lines before it are equal once `UdpSocket::send` without a peer gives `EDESTADDRREQ` |
| `library/paths/attributes` | missing, and the test | `chown` answers EPERM (Windows has no users); a file time has steps of 100 ns on Windows, where the test sets 999,999,999 ns; a symlink has length 0 here, 5 on Linux |
| `library/process/exit` | the test | `process::exit(-249)` is a status of 32 bits on Windows, as with Rust's `std`; Linux keeps the low 8, which are 7 |
| `library/paths/copies` | the test | `fs::copy` of a file onto itself: Linux cuts the file and gives 0, Windows answers `EBUSY` and changes nothing (documented in `os/windows/files/copying.rt`) |
