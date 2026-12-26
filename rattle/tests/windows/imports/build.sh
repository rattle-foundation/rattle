#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# build.sh COMPILER LIBDIR OUT LINKER: links each program of src/ for Windows into OUT/NAME.exe, reads each file back
# with check_mapped.py, and requires that each program of errors/ is refused with its message, by the compiler or by the
# link. One of them, conditional_library.rs, is refused only if it is compiled for Windows: compiled for Linux, it has
# to link. Run the files of src/ on Windows with run.cmd.
#
# COMPILER is a `rattle` (or `bootstrap`) that makes the objects, LINKER is the program `link_windows`. LIBDIR holds
# the standard library built for Windows (`--target x86_64-windows`, which has `std::os::windows`): core, os, access,
# heap, global, alloc and std, each with .object, .interface and .codegen-interface. These programs call Windows
# through that interface, which `../build.sh`'s do not.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
compiler=$(realpath "$1"); lib=$(realpath "$2"); out=$(realpath -m "$3"); linker=$(realpath "$4")
checker=$here/../check_mapped.py
libs=core,os,access,heap,global,alloc,std
options=(); for name in ${libs//,/ }; do options+=(--interface "$lib/$name.interface" --codegen-interface "$lib/$name.codegen-interface"); done
mkdir -p "$out"

# The closed list in the compiler is the interface that std has to Windows.
python3 -B "$here/../../../compiler/backend/windows/check/windows_imports.py" --check
python3 -B "$here/../../../compiler/backend/windows/check/windows_imports.py" --list > "$out/imports.txt"

# The table: the runtime's 14 functions first (three of the synch DLL, then eleven of `kernel32.dll`), then what the program calls from `kernel32.dll` in
# the order of the list (the order of kernel32.rt), then each other DLL in the order of the list with its functions in
# that order too. A function that the runtime imports already keeps its slot. The entry is the first instruction of
# the runtime's `_start` (and rsp, -16).
runtime=api-ms-win-core-synch-l1-2-0.dll!WaitOnAddress,api-ms-win-core-synch-l1-2-0.dll!WakeByAddressSingle,api-ms-win-core-synch-l1-2-0.dll!WakeByAddressAll,kernel32.dll!TerminateProcess,kernel32.dll!GetStdHandle,kernel32.dll!WriteFile,kernel32.dll!VirtualAlloc,kernel32.dll!VirtualFree,kernel32.dll!SetErrorMode,kernel32.dll!CreateThread,kernel32.dll!CloseHandle,kernel32.dll!SwitchToThread,kernel32.dll!GetLastError,kernel32.dll!VirtualQuery
entry=4883e4f0
# `println!` from `std`'s Windows layer, which every program here that prints reaches (it writes to a console, a file,
# a pipe or a socket, so it reaches `ws2_32.dll` too).
k=kernel32.dll!; printing=${k}GetLastError,${k}GetConsoleMode,${k}WriteConsoleW,${k}GetFileType,ws2_32.dll!WSAGetLastError,ws2_32.dll!send,ws2_32.dll!sendto,ws2_32.dll!getsockopt
# What each program's code reaches besides the runtime's 14 (`--uses`: the table is those, in the order of the closed list).
# GetStdHandle and GetLastError are among the 14.
declare -A table=(
  [each_dll]="$printing,${k}GetCurrentProcess,${k}GetCurrentProcessId,${k}GetStdHandle,${k}SetLastError,bcryptprimitives.dll!ProcessPrng,iphlpapi.dll!GetNetworkParams,ws2_32.dll!WSAStartup,ws2_32.dll!WSACleanup"
  [args]="$printing,${k}CreateFileW,${k}ReadFile,${k}SetFilePointerEx,${k}CloseHandle"
  [std_use]="$printing,${k}GetModuleFileNameW,${k}GetCommandLineW,${k}GetEnvironmentStringsW,${k}FreeEnvironmentStringsW,${k}Sleep,${k}CompareStringOrdinal,${k}QueryPerformanceCounter,${k}QueryPerformanceFrequency,${k}GetSystemTimePreciseAsFileTime"
  [unused]="$printing,${k}GetCurrentProcessId"
  [pointer]="$printing,${k}SetLastError"
  [system]="$printing,${k}SetLastError,${k}GetCurrentProcessId"
  [table]="$printing,${k}SetLastError"
  [library]="$printing,${k}SetLastError"
  [declared_unknown]=""
)

for source in "$here"/src/*.rt; do
  name=$(basename "$source" .rt)
  [ -n "${table[$name]+set}" ] || { echo "FAIL: build.sh has no table for $name"; exit 1; }
  # `extern "system"` is Microsoft's convention only if the crate is compiled for Windows.
  target=(); grep -q 'extern "system"' "$source" && target=(--target x86_64-windows)
  "$compiler" object --library-crates $libs --crate-name app --output "$out/$name.object" --baseline "${target[@]}" "${options[@]}" "$source"
  "$linker" link --unproved --target x86_64-windows --library-crates $libs --crate-name app --output "$out/$name.exe" "$out/$name.object" "$lib"/*.object
  python3 -B "$checker" "$out/$name.exe" --uses "${table[$name]}" --entry "$entry"
done

# A program that the link refuses, with the message that names the cause.
refused() {
  local message=$1 name=$2 target=()
  grep -q 'extern "system"' "$here/errors/$name.rt" && target=(--target x86_64-windows)
  "$compiler" object --library-crates $libs --crate-name app --output "$out/$name.object" --baseline "${target[@]}" "${options[@]}" "$here/errors/$name.rt"
  if "$linker" link --unproved --target x86_64-windows --library-crates $libs --crate-name app --output "$out/$name.exe" "$out/$name.object" "$lib"/*.object 2> "$out/$name.stderr"; then
    echo "FAIL: the link of errors/$name.rt should have been refused"; exit 1
  fi
  grep -qF -- "$message" "$out/$name.stderr" || { echo "FAIL: wrong message for errors/$name.rt:"; cat "$out/$name.stderr"; exit 1; }
  [ ! -e "$out/$name.exe" ] || { echo "FAIL: a refused link left $name.exe"; exit 1; }
  echo "OK   refused: errors/$name.rt: $message"
}
refused "imports \`NotInTheList\` from Windows, which is not in the list" system_import

# rejected MESSAGE FILE [OPTION...]: a program that the compiler refuses with these options, with the message that names the
# cause. If it doesn't, this links the object for Windows and shows what the program would import.
rejected() {
  local message=$1 file=$2 name=${2%.*}
  if "$compiler" object --library-crates $libs --crate-name app --output "$out/$name.object" --baseline "${@:3}" "${options[@]}" "$here/errors/$file" 2> "$out/$name.stderr"; then
    echo "FAIL: errors/$file should have been refused by the compiler (options: ${*:3})"
    "$linker" link --unproved --target x86_64-windows --library-crates $libs --crate-name app --output "$out/$name.exe" "$out/$name.object" "$lib"/*.object &&
      python3 -B "$checker" "$out/$name.exe"
    exit 1
  fi
  grep -qF -- "$message" "$out/$name.stderr" || { echo "FAIL: wrong message for errors/$file:"; cat "$out/$name.stderr"; exit 1; }
  echo "OK   rejected: errors/$file ${*:3}: $message"
}
rejected 'expected `extern "C" fn() -> ()`, found `extern "win64" fn() -> ()`' system_not_c.rt --target x86_64-windows
rejected "Windows' own functions come from" unknown_library.rt
rejected "Windows' own functions come from" unknown_library.rt --target x86_64-windows

# A `cfg` that doesn't hold removes the attribute, so the convention alone decides.
rejected "Windows' own functions come from" conditional_library.rs --target x86_64-windows
"$compiler" object --library-crates $libs --crate-name app --output "$out/conditional_library.object" --baseline "${options[@]}" "$here/errors/conditional_library.rs"
"$linker" link --unproved --target x86_64-windows --library-crates $libs --crate-name app --output "$out/conditional_library.exe" "$out/conditional_library.object" "$lib"/*.object
python3 -B "$checker" "$out/conditional_library.exe" --uses "$printing,ws2_32.dll!listen" --entry "$entry"

refused "imports \`NotInTheList\` from Windows, which is not in the list" unknown_import
refused "imports \`WaitOnAddress\` from Windows, which is not in the list" synch_import
refused "calls C code through \`ExitProcess\`" c_import
