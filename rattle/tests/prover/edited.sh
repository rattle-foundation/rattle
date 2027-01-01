#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# A file that is saved while a step runs leaves no answer: the step says which file, ends with 4, and writes nothing.
source "$(dirname "$0")/steps.sh"
library=lib

# edited FILE TEXT STEP CRATE ARGUMENT...: the step reads FILE, then waits for its module `held`, a pipe. FILE is
# changed while it waits, so the change falls between the step's two reads of it, and the step has to end with 4,
# say which file, and write nothing.
edited() {
  local file=$1 text=$2 status=0 writer
  printf '%s\nmod held;\n' "$text" > "$file"
  rm -f "$work/held.rt" "$work/$4.$3"
  mkfifo "$work/held.rt"
  {
    # Opening a pipe to write waits until the step has opened it to read.
    exec 3> "$work/held.rt"
    printf '%s\nmod held;\n// edited\n' "$text" > "$file.new"
    mv "$file.new" "$file"
    # An empty file takes the pipe's place, and the empty pipe ends: the module reads the same both times.
    : > "$work/held.new"
    mv "$work/held.new" "$work/held.rt"
  } &
  writer=$!
  timeout 100 "$RATTLE" "$3" --crate-name "$4" --library-crates "$library" --threads 8 --output "$work/$4.$3" \
    "${@:5}" 2> "$work/errors" || status=$?
  # (A step that never opened the pipe left the writer waiting.)
  kill "$writer" 2> /dev/null || :
  wait "$writer" 2> /dev/null || :
  [ $status = 4 ] && grep -qF "$file" "$work/errors" && grep -q "changed while this step ran" "$work/errors" &&
    [ ! -e "$work/$4.$3" ] || {
    echo "expected status 4, $file named as changed and no output, from: ${*:3}, got $status"
    cat "$work/errors"
    exit 1
  }
}

step logic lib "${logic[@]}"
text='pub fn one() -> u8 { 1 }'

# The source of a crate, in each step that reads it.
edited "$work/lib.rt" "$text" interface lib "$work/lib.rt"
edited "$work/lib.rt" "$text" mir lib "$work/lib.rt"

# A step that was told to keep no record of its inputs reads them just as much.
edited "$work/lib.rt" "$text" contracts lib "${logic[@]}" --checked-logic "$work/lib.logic" --untracked "$work/lib.rt"

# A symbolic link is followed, so an edit of what it leads to counts too.
ln -s lib.rt "$work/lib.rt.link.rt"
edited "$work/lib.rt" "$text" interface lib "$work/lib.rt.link.rt"

# Without a writer, the same step is fine.
printf '%s\n' "$text" > "$work/lib.rt"
step interface lib "$work/lib.rt"
step contracts lib "${logic[@]}" --checked-logic "$work/lib.logic" --untracked "$work/lib.rt"

# A pipe gives its text once. What the step was given as a descriptor can't be another now, so it isn't read again.
printf '%s\n' "$text" | step interface lib /dev/stdin || { echo "a source on standard input was refused"; exit 1; }
step interface lib <(printf '%s\n' "$text") || { echo "a source in <(..) was refused"; exit 1; }

# A null device gives the same empty input on every open, even through a link.
ln -s /dev/null "$work/null.rt"
for source in /dev/null "$work/null.rt"; do
  rm -f "$work/lib.interface"
  step interface lib "$source" && [ -s "$work/lib.interface" ] || {
    echo "expected an interface for $source"
    exit 1
  }
done

# refuses FILE STEP ARGUMENT...: the step ends by itself, with 4, says that FILE is a pipe now, and writes nothing.
refuses() {
  local status=0
  rm -f "$work/lib.$2"
  timeout 100 "$RATTLE" "$2" --crate-name lib --library-crates "$library" --output "$work/lib.$2" "${@:3}" \
    2> "$work/errors" || status=$?
  [ $status = 4 ] && grep -qF "$1, which is a pipe or a device now, may have changed" "$work/errors" &&
    [ ! -e "$work/lib.$2" ] || {
    echo "expected status 4 and that $1 is a pipe now, from: ${*:2}, got $status"
    cat "$work/errors"
    exit 1
  }
}

# At any other path there may have been a file before, so a pipe is no answer, and the step doesn't wait for more text.
mkfifo "$work/pipe.rt"
printf '%s\n' "$text" > "$work/pipe.rt" &
refuses "$work/pipe.rt" interface "$work/pipe.rt"

# The step has read the file, and waits for its antt file, when a pipe takes the file's place.
mkfifo "$work/Lib.antt" "$work/new.rt"
{
  exec 3> "$work/Lib.antt"
  mv "$work/new.rt" "$work/lib.rt"
  echo '-- none' > "$work/saved"
  mv "$work/saved" "$work/Lib.antt"
  echo '-- none' >&3
} &
refuses "$work/lib.rt" contracts "${logic[@]}" --checked-logic "$work/lib.logic" --untracked "$work/lib.rt" \
  --antt "Lib.antt=$work/Lib.antt"
