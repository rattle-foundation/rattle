# `std::process::Command` on Windows

`src/main.rs` starts itself as its own child (`--echo`, `--exit`, `--fill`, ...), so that what each child received is seen exactly:

- arguments with quotes, spaces, `%`, `^`, `&`, `|`, trailing backslashes, an empty one, a newline and Unicode;
- a zero byte, a missing program, a directory, a file that is no program, a folder that is not there;
- exit codes (0, 3, 255, 256, -1, 1000), the environment (set, removed, cleared, Unicode) and the current folder;
- the three streams, and a megabyte on each of two pipes read without a deadlock;
- `try_wait`, `kill` and `wait`;
- `.bat` and `.cmd` files: Rust passes an argument on to them only if it can quote it, and refuses the others with `InvalidInput`;
- a program that is looked up: Rust does not look in the current folder for a name with no folder, and neither must we;
- a child that outlives its parent, and 100 starts in a row.

`expected.txt` is what Rust's own `std` printed for the same source (rustc 1.99.0-nightly, Windows Server 2025). Run it with an unpacked
Windows package:

    powershell -NoProfile -ExecutionPolicy Bypass -File check.ps1 -Package DIR

It ends with `command: N of M lines as Rust prints them`. A package whose `std` cannot start a program yet fails to build it or prints
`Unsupported` lines.
