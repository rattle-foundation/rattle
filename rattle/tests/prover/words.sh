#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Runs steps with their words in a file, as `rattle @FILE`, and checks that they do what they do with the words on the
# command line. Then it checks what a file gets that can't hold a command line.
source "$(dirname "$0")/steps.sh"

# both STATUS WORD...: this command, given in both ways, has the same status, output, messages and files. It writes to
# the folder $work/out. Left out are antt's cache and its note that memory is short, which has another number each time.
both() {
  local expected=$1 way status
  shift
  { [ $# = 0 ] || printf '%s\n' "$@"; } > "$work/words"
  for way in direct file; do
    rm -rf "$work/out" "$work/$way"
    mkdir "$work/out"
    status=0
    if [ "$way" = file ]; then set -- "@$work/words"; fi
    "$RATTLE" "$@" > "$work/out/stdout" 2> "$work/out/stderr" || status=$?
    [ $status = "$expected" ] || { echo "$way: status $status and not $expected"; cat "$work/out/stderr"; exit 1; }
    mv "$work/out" "$work/$way"
  done
  diff -r -x '*.cache' -I '^antt: memory is short' "$work/direct" "$work/file"
}

cat > "$work/proofs.antt" << 'END'
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where
from Rattle.app.crate.needs use main-returns-goal

pub main-returns {𝓁} : main-returns-goal {𝓁}
main-returns known = grind_qf
END
prove() {
  local options=(--crate-name app --library-crates app --threads 8 "${logic[@]}")
  echo "fn main() -> u8 ensures { result ≡ $2 } { 7 }" > "$work/main.rt"
  both 0 contracts "${options[@]}" --output "$work/out/app.contracts" "$work/main.rt"
  cp -r "$work"/file/app.contracts* "$work"
  both "$1" theorem --then-typing "${options[@]}" --output "$work/out/app.theorem" --contracts "$work/app.contracts" \
    --antt "Lib.antt=$work/proofs.antt" "$work/main.rt"
}
prove 0 7
[ -e "$work/file/app.theorem" ]

# A file that a step writes beside its output is made anew, so what the old one was linked to stays. One that was a link to
# the output or to another file beside it gets its own text.
echo kept > "$work/kept"
cp "$work/app.contracts.records" "$work/records"
for target in "$work/kept" app.contracts app.contracts.below; do
  rm "$work/app.contracts.records"
  if [ "$target" = "$work/kept" ]; then ln "$target" "$work/app.contracts.records"; else ln -s "$target" "$work/app.contracts.records"; fi
  "$RATTLE" contracts --crate-name app --library-crates app --threads 8 "${logic[@]}" --output "$work/app.contracts" "$work/main.rt"
  cmp "$work/app.contracts.records" "$work/records"
done
[ "$(cat "$work/kept")" = kept ]

# There is no answer if the file changes meanwhile, here as soon as the old output is gone. The proof takes far longer.
printf '%s\n' theorem --then-typing --crate-name app --library-crates app --threads 8 "${logic[@]}" --contracts "$work/app.contracts" \
  --antt "Lib.antt=$work/proofs.antt" --output "$work/late.theorem" "$work/main.rt" > "$work/words"
touch "$work/late.theorem"
{
  for _ in {1..6000}; do [ -e "$work/late.theorem" ] || break; sleep 0.01; done
  echo --version >> "$work/words"
} &
status=0
"$RATTLE" "@$work/words" 2> "$work/errors" || status=$?
wait
[ $status = 4 ] && grep -qF "words changed while this step ran" "$work/errors" && [ ! -e "$work/late.theorem" ] || {
  echo "status $status and not 4"
  cat "$work/errors"
  exit 1
}

prove 1 3
[ ! -e "$work/file/app.theorem" ]
grep -qF "the goal does not follow" "$work/file/stderr"

# `logic` first writes what it begins with, and not into a file that is linked to the old one.
begin() {
  "$RATTLE" logic --crate-name begun --threads 8 --output "$work/begun" "${logic[@]}" < /dev/null &
  while kill -0 $! && { [ ! -s "$work/begun/begun" ] || [ "$work/begun/begun" -ef "$work/linked" ]; }; do sleep 0.1; done
  kill $! || true
  wait $! || true
}
begin
ln "$work/begun/begun" "$work/linked"
begin
[ -s "$work/begun/begun" ]
[ ! "$work/begun/begun" -ef "$work/linked" ]

# What follows names its files from the scratch folder.
RATTLE=$(realpath -s "$RATTLE")
cd "$work"

# A path keeps its blanks, and an `@` in the file means itself.
mkdir -p "@a folder"
echo 'fn main() {}' > "@a folder/main.rt"
both 0 interface --crate-name app --output out/app.interface "@a folder/main.rt"
both 0 --version
both 0 --help
both 1 interface
both 1

# refused MESSAGE WORD...: these words get this error.
refused() {
  fails "$RATTLE" "${@:2}" && grep -qF "$1" errors || { echo "expected for ${*:2}: $1"; cat errors; exit 1; }
}

# An `@other` in the file leads to no other file, and beside another word `@words` leads to none either.
echo --version > other
echo @other > words
refused "usage: rattle STEP" @words
for word in --print --version; do
  echo "$word" > words
  refused "usage: rattle STEP" @words target-list
done
echo target-list > words
refused 'and not `@words`' --print @words

# Only the last line may lack its line feed.
printf -- '--version' > words
"$RATTLE" @words | diff - <("$RATTLE" --version)
printf -- '--print\n\ntarget-list\n' > words
refused "line 2 of words is empty" @words
printf -- '--print\ntarget-list\n\n' > words
refused "line 3 of words is empty" @words
printf -- '--print\r\ntarget-list\r\n' > words
refused "line 1 of words has a carriage return" @words
printf -- '--print\ntarget-list\0\n' > words
refused "line 2 of words has a NUL" @words
printf -- '--print\ntarget-list\xff\n' > words
refused "line 2 of words isn't UTF-8" @words
printf -- '--print\ntarget-list\xff' > words
refused "line 2 of words isn't UTF-8" @words
# What `Set-Content -Encoding utf8` of Windows PowerShell 5.1 writes.
printf -- '\xef\xbb\xbf--version\r\n' > words
refused "words begins with a byte order mark" @words
# No command has more than 16 MiB, and of a file without an end no more is read.
head -c 16777216 /dev/zero > words
refused "line 1 of words has a NUL" @words
printf a >> words
refused "words has more than 16777216 bytes" @words
refused "/dev/zero has more than 16777216 bytes" @/dev/zero
rm words
refused "can't read words" @words

# The file is an input of the step, which neither writes over it nor removes it.
kept() {
  printf '%s\n' "${@:2}" > "$1"
  cp "$1" before
  refused "writing $1 would overwrite an input" "@$1"
  cmp "$1" before
}
kept words expand --crate-name app --output words "@a folder/main.rt"
kept list.axioms expand --crate-name app --output list "@a folder/main.rt"
kept app.rtc interface --crate-name app --output app.interface --codegen-output app.rtc "@a folder/main.rt"
kept app.rtg bodies --crate-name app --output app.rtb --export-output app.rtg "@a folder/main.rt"
# If it is ever taken, this step goes on until its input ends.
kept app.partial build --incremental --unproved --crate-name app --output app "app=@a folder/main.rt" < /dev/null
mkdir checked
kept checked/libraries logic --crate-name checked --output checked
kept checked/begun logic --crate-name checked --output checked

# These are the files that `contracts` left above, so one that it gets later is in here too.
count=0
for path in app.contracts*; do
  [ -f "$path" ] || continue
  kept "$path" contracts --crate-name app --output app.contracts main.rt
  count=$((count + 1))
done
[ $count -ge 4 ] || { echo "contracts left $count files and not 4"; exit 1; }

# By any other name it is the same file.
mkdir -p deep
ln -s . here
for output in ./words "$PWD/words" deep/../words here/words; do
  printf '%s\n' expand --crate-name app --output "$output" "@a folder/main.rt" > words
  cp words before
  refused "writing $output would overwrite an input, words" @words
  cmp words before
done
printf '%s\n' expand --crate-name app --output ./list "@a folder/main.rt" > list.axioms
refused "writing ./list.axioms would overwrite an input, list.axioms" @list.axioms

# A step can have its words in a file that only another step would write.
for name in list.partial list.records; do
  printf '%s\n' expand --crate-name app --output list "@a folder/main.rt" > $name
  "$RATTLE" @$name
done
