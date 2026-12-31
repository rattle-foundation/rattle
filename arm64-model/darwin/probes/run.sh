#!/bin/sh
# Run the final Branch B probe sources on Apple silicon macOS.
# Set P to the directory containing probe_syscalls.c, probe_write_call.S, probe_write_abi.c.
# Writes all outputs into the current scratch directory ($O).
set -u
: "${P:?set P to the probe source directory}"
say() { echo "$1 exit=$2" >> status.txt; }
: > status.txt
shasum -a 256 "$P/probe_syscalls.c" "$P/probe_syscalls_call.S" "$P/probe_write_call.S" "$P/probe_write_abi.c" > source-sha256.txt
sw_vers > versions.txt
sysctl -n machdep.cpu.brand_string >> versions.txt
clang --version | grep -v InstalledDir >> versions.txt
clang -arch arm64 -O2 "$P/probe_syscalls_call.S" "$P/probe_syscalls.c" -o probe_syscalls 2> build.txt; say "build probe_syscalls" $?
./probe_syscalls > p2.txt; say "./probe_syscalls" $?
clang -arch arm64 -O2 "$P/probe_write_call.S" "$P/probe_write_abi.c" -o probe_write_abi 2>> build.txt; say "build probe_write_abi" $?
./probe_write_abi > p3.txt; say "./probe_write_abi" $?
