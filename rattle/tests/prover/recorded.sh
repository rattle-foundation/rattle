#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Edits what a proof was made from, after its step has ended. The next step has to notice.
source "$(dirname "$0")/steps.sh"
library=core

prove() {
  step "$@" "${logic[@]}" --checked-logic "$work/core.logic"
}

verdict() {
  prove verdict app --fuel 0 --no-fallback "$work/app.theorem"
}

# refused TEXT COMMAND...
refused() {
  fails "${@:2}" && grep -q "$1" "$work/errors" ||
    { echo "expected an error with: $1"; cat "$work/errors"; exit 1; }
}

step logic core "${logic[@]}"

# A spec's file may have any name.
echo 'fn main() -> u8 { 7 }' > "$work/app.rt"
echo '-- none' > "$work/specs.txt"
prove contracts app --antt "Lib.antt=$work/specs.txt" "$work/app.rt"
prove theorem app --contracts "$work/app.contracts" "$work/app.rt"
verdict
echo >> "$work/specs.txt"
refused 'out of date, since .*specs.txt' verdict

# A file may leave itself out.
echo 'macro_rules! declare { () => { mod part; }; } declare!(); fn main() -> u8 { 7 }' > "$work/app.rs"
echo '#![cfg(test)]' > "$work/part.rs"
prove theorem app "$work/app.rs"
verdict
echo 'pub fn now_in() {}' > "$work/part.rs"
refused 'out of date, since .*part.rs' verdict
rm "$work/part.rs"

# A module may have only one file.
echo 'mod part; fn main() -> u8 { part::get() }' > "$work/app.rt"
echo 'pub fn get() -> u8 { 7 }' > "$work/part.rt"
prove theorem app "$work/app.rt"
mkdir "$work/part"
for rival in part.rs part/mod.rs; do
  verdict
  touch "$work/$rival"
  refused "out of date, since .*$rival is a second file" verdict
  rm "$work/$rival"
done

# Nor may it have one whose word means x86_64-linux, which no target reads: a step that loads it would stop.
for file in part.rt part.rs part/mod.rs; do
  rm -f "$work/part.rt"
  echo 'pub fn get() -> u8 { 7 }' > "$work/$file"
  prove contracts app "$work/app.rt"
  prove theorem app --contracts "$work/app.contracts" "$work/app.rt"
  verdict
  for word in linux x86_64-linux; do
    echo > "$work/part.$word.rt"
    refused "app.theorem is out of date, since .*/part.$word.rt is there, and no target reads a file with that name" verdict
    refused "no target reads .*/part.$word.rt" step interface app "$work/app.rt"
    mv "$work/part.$word.rt" "$work/kept.rt"
    verdict
  done
  # Those of other targets, and one with the root's name, change nothing here.
  for other in part.{windows,arm64-macos,aarch64-linux,macos,arm64-linux,x86_64-windows,other} app.linux; do
    touch "$work/$other.rt"
    verdict
    rm "$work/$other.rt"
  done
  [ $file = part.rt ] || rm "$work/$file"
done

# What can't be read stops a load too, but for a `NAME/mod.rs`, and a folder counts as not there.
# in_the_way PATH: the theorem is out of date with it, and a step that loads the crate stops at it.
in_the_way() {
  refused "app.theorem is out of date, since .*/$1 is " verdict
  refused "can't read .*/$1" step interface app "$work/app.rt"
}
echo 'pub fn get() -> u8 { 7 }' > "$work/part.rt"
prove theorem app "$work/app.rt"
for file in part.rs part.linux.rt part.x86_64-linux.rt; do
  mkdir "$work/$file"
  verdict
  step interface app "$work/app.rt"
  rmdir "$work/$file"
  # A link to itself can't be read, whoever runs this.
  ln -s "$file" "$work/$file"
  in_the_way "$file"
  rm "$work/$file"
done
ln -s mod.rs "$work/part/mod.rs"
verdict
step interface app "$work/app.rt"
rm "$work/part/mod.rs"
# The file of `r#mod` is no `NAME/mod.rs`, though it is spelled like one.
echo 'mod r#mod; fn main() -> u8 { r#mod::get() }' > "$work/app.rt"
mkdir "$work/mod"
echo 'pub fn get() -> u8 { 7 }' > "$work/mod/mod.rs"
prove theorem app "$work/app.rt"
verdict
ln -s mod.rs "$work/mod.rs"
in_the_way mod.rs
rm "$work/mod.rs"
rm -r "$work/mod"
echo 'mod part; fn main() -> u8 { part::get() }' > "$work/app.rt"

# Contracts record it too.
echo 'pub fn get() -> u8 { 7 }' > "$work/part.rt"
prove contracts app "$work/app.rt"
echo > "$work/part.linux.rt"
refused 'app.contracts is out of date, since .*/part.linux.rt is there' \
  prove typing app --contracts "$work/app.contracts" "$work/app.theorem"
rm "$work/part.linux.rt"

# The files beside contracts go with them.
echo 'pub struct It { pub value: u8 } pub fn get() -> u8 { 7 }' > "$work/lib.rt"
prove contracts lib "$work/lib.rt"
for extension in records layouts; do cp "$work/lib.contracts.$extension" "$work/older.$extension"; done
echo 'pub struct It { pub value: u64 } pub fn get() -> u8 { 7 } pub fn more() {}' > "$work/lib.rt"
step interface lib "$work/lib.rt"
prove contracts lib "$work/lib.rt"
prove theorem lib --contracts "$work/lib.contracts" "$work/lib.rt"
prove typing lib --contracts "$work/lib.contracts" "$work/lib.theorem"

# with_older EXTENSION FILE COMMAND...
with_older() {
  cp "$work/lib.contracts.$1" "$work/newer"
  cp "$2" "$work/lib.contracts.$1"
  refused "lib.contracts.$1 wasn't made with" "${@:3}"
  mv "$work/newer" "$work/lib.contracts.$1"
}

with_older layouts "$work/older.layouts" prove typing lib --contracts "$work/lib.contracts" "$work/lib.theorem"
with_older records "$work/app.contracts.layouts" \
  prove theorem lib --contracts "$work/lib.contracts" "$work/lib.rt"
with_older below "$work/older.layouts" prove theorem lib --contracts "$work/lib.contracts" "$work/lib.rt"

# A tree is copied with its proof, whose paths are absolute. The copy's sources count, once they differ.
mkdir -p "$work/tree/src" "$work/tree/out"
echo 'mod part; fn main() -> u8 { part::get() }' > "$work/tree/src/app.rt"
echo 'pub fn get() -> u8 { 7 }' > "$work/tree/src/part.rt"
"$RATTLE" theorem --crate-name app --library-crates core --threads 8 --output "$work/tree/out/app.theorem" \
  "${logic[@]}" --checked-logic "$work/core.logic" "$work/tree/src/app.rt"

# verdict_in TREE
verdict_in() {
  "$RATTLE" verdict --crate-name app --library-crates core --threads 8 --output "$1/out/app.verdict" \
    "${logic[@]}" --checked-logic "$work/core.logic" --fuel 0 --no-fallback "$1/out/app.theorem"
}

cp -r "$work/tree" "$work/copy"
verdict_in "$work/copy"
echo 'pub fn get() -> u8 { 8 }' > "$work/copy/src/part.rt"
refused 'out of date, since it was made from .*tree/src/part.rt, and .*copy/src/part.rt' verdict_in "$work/copy"
verdict_in "$work/tree"
cp "$work/tree/src/part.rt" "$work/copy/src/part.rt"
touch "$work/copy/src/part.rs"
refused 'copy/src/part.rs is a second file' verdict_in "$work/copy"
rm "$work/copy/src/part.rs"
for word in linux x86_64-linux; do
  touch "$work/copy/src/part.$word.rt"
  refused "out of date, since .*copy/src/part.$word.rt is there" verdict_in "$work/copy"
  verdict_in "$work/tree"
  mv "$work/copy/src/part.$word.rt" "$work/tree/src/part.$word.rt"
  refused "out of date, since .*tree/src/part.$word.rt is there" verdict_in "$work/copy"
  rm "$work/tree/src/part.$word.rt"
  verdict_in "$work/copy"
done
for file in part.rs part.linux.rt part.x86_64-linux.rt; do
  ln -s "$file" "$work/copy/src/$file"
  refused "out of date, since .*copy/src/$file is " verdict_in "$work/copy"
  rm "$work/copy/src/$file"
done
mkdir "$work/copy/src/part"
ln -s mod.rs "$work/copy/src/part/mod.rs"
verdict_in "$work/copy"
rm -r "$work/copy/src/part"
rm "$work/copy/src/part.rt"
refused "copy/src/part.rt can't be read" verdict_in "$work/copy"

# With no sources beside it, a proof still goes by those that it was made from.
mkdir -p "$work/alone/out"
cp "$work/tree/out/app.theorem" "$work/alone/out/"
verdict_in "$work/alone"
