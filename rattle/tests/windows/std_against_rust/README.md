# `std` on Windows against Rust's

Each program in `src/` is built by Rattle and by rustc, run, and the two outputs are compared line by line. No expected
output is stored. The programs print nothing that [the page on Windows](../../../docs/windows.md#where-std-answers-otherwise-than-rusts)
says is different, so every line has to be the same.

Run it on a Windows machine with an unpacked Windows package and rustc:

    powershell -NoProfile -ExecutionPolicy Bypass -File check.ps1 -Package DIR

`-Only paths` runs one program. It writes only into a new folder of `work`.

On Linux, `check.sh PACKAGE [NAME]...` does the same with a Linux package, for the programs that run on both.
