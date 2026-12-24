#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# A library's theorem isn't proved until its statics are typed, so a step outside Bazel has to say that it will be.
source "$(dirname "$0")/steps.sh"
library=lib

# raw STEP CRATE ARGUMENT...: the step as it is, with none of the words that `step` adds.
raw() {
  "$RATTLE" "$1" --crate-name "$2" --library-crates "$library" --threads 8 --output "$work/$2.$1" "${@:3}"
}

echo 'pub fn one() -> u8 { 1 }' > "$work/lib.rt"
echo 'fn main() -> u8 { 7 }' > "$work/app.rt"
step logic lib "${logic[@]}"
step interface lib "$work/lib.rt"
raw contracts lib "${logic[@]}" --checked-logic "$work/lib.logic" "$work/lib.rt"

# A library's theorem with its own contracts is refused, and leaves no theorem.
theorem=(theorem lib "${logic[@]}" --checked-logic "$work/lib.logic" --contracts "$work/lib.contracts" "$work/lib.rt")
if ! fails raw "${theorem[@]}" || ! grep -qF -- "--then-typing" "$work/errors"; then
  echo "expected a refusal that names --then-typing"
  cat "$work/errors"
  exit 1
fi
[ ! -e "$work/lib.theorem" ]

# With the word it is made, and the typing step then passes.
raw "${theorem[@]}" --then-typing
raw typing lib "${logic[@]}" --checked-logic "$work/lib.logic" "$work/lib.theorem"

# A program needs no word: its verdict does the typing.
raw contracts app "${logic[@]}" --checked-logic "$work/lib.logic" "$work/app.rt"
raw theorem app "${logic[@]}" --checked-logic "$work/lib.logic" --contracts "$work/app.contracts" "$work/app.rt"
