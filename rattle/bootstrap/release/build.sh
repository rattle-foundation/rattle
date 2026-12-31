#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# build.sh PROGRAM.rt [OUTPUT] [OPTION]...
#
# Compiles a one-file Rattle program against the standard library in std/, with the `rattle` binary beside
# this script: the `rattle build --unproved` of the project's README. NO PROOFS are checked, so Rattle
# guarantees nothing for the program, as the README says of such builds.
#
# OUTPUT defaults to PROGRAM without `.rt`. Each OPTION is passed on to `rattle build`: -O3 runs every
# pass, --watch builds again whenever the file changes. `./rattle --help` lists the others.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
[ $# -ge 1 ] && [ -f "$1" ] && [[ $1 == *.rt ]] || { echo "usage: build.sh PROGRAM.rt [OUTPUT] [OPTION]..." >&2; exit 2; }
# The path without links and `..`, also if its end does not exist yet: `realpath -m`, which only GNU has.
resolved() {
  realpath "$1" 2> /dev/null && return
  local folder last
  folder=$(resolved "$(dirname "$1")") last=$(basename "$1")
  case $last in
    .) echo "$folder" ;;
    ..) dirname "$folder" ;;
    *) echo "${folder%/}/$last" ;;
  esac
}
program=$(realpath "$1"); shift
output=${program%.rt}
if [ $# -ge 1 ] && [[ $1 != -* ]]; then output=$(resolved "$1"); shift; fi
std=${RATTLE_STD:-$here/std}
[ -f "$std/std.rti" ] || { echo "build.sh: no standard library in $std (make-std.sh builds one)" >&2; exit 2; }
libraries=core,os,access,heap,global,alloc,std
# The crate's name comes from the file's, as rustc does it: a `-` or any other character that a name can't
# have becomes `_`. Unlike rustc, Rattle refuses a name that starts with a digit (as does Cargo, for a
# package), and `crate`, `self`, `Self`, `super` and `extern` too, so those get a `_` in front, and a name
# that is only `_` is called `app`. The program's own file name is unchanged.
name=$(basename "${program%.rt}" | tr -c 'a-zA-Z0-9_\n' '_')
case $name in
  [0-9]*|crate|self|Self|super|extern) name=_$name ;;
  _) name=app ;;
esac
built=()
for library in ${libraries//,/ }; do built+=("$library=$std/$library.rti"); done
"$here/rattle" build --unproved --crate-name "$name" --output "$output" --library-crates "$libraries" "$@" "${built[@]}" "$name=$program,core,std"
