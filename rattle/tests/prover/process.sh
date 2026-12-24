#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# A program that starts another program, as `std::process::Command` does, gets no verdict at any level, and the
# refusal says so. Only a build with no theorem links the calls that it makes (`rattle build --unproved`).
source "$(dirname "$0")/steps.sh"
library=std

proving_step() {
  step "$@" "${logic[@]}" --checked-logic "$work/std.logic" --untracked
}

cat > "$work/Lib.antt" << 'END'
pub from native.List use lengths as default_tactic
END
proofs=(--antt "Lib.antt=$work/Lib.antt")

# `std::process` is an unproved module of the library, as the real one is.
cat > "$work/std.rt" << 'END'
#[lang = "prelude"] pub mod prelude {}
pub fn status() -> u8 ensures { result ≡ 7 } { 7 }
pub mod process { pub fn spawn() -> u8 { 9 } }
END

step logic std "${logic[@]}"
step interface std "$work/std.rt"
step codegen-interface std "$work/std.rt"
proving_step contracts std "$work/std.rt"
proving_step theorem std --sliced --unproved-module process --contracts "$work/std.contracts" "${proofs[@]}" "$work/std.rt"
proving_step typing std "$work/std.theorem"

# verdict LEVEL BODY: LEVEL is words, such as `-O3 --whole-program`, or nothing.
verdict() {
  local source=(--interface "$work/std.interface" --codegen-interface "$work/std.codegen-interface" "$work/app.rt")
  echo "fn main() -> u8 ensures { result ≡ 7 } { $2 }" > "$work/app.rt"
  rm -f "$work/app.verdict"
  proving_step theorem app --contracts "$work/std.contracts" "${proofs[@]}" "${source[@]}" &&
    proving_step verdict app $1 "$work"/{std,app}.theorem
}

fail() {
  echo "$1"
  exit 1
}

for level in '' --baseline -O3 '-O3 --whole-program'; do
  verdict "$level" 'std::status()' || fail "no verdict for a program that starts nothing, at '$level'"
  [ -s "$work/app.verdict" ] || fail "no executable at '$level'"

  if ! fails verdict "$level" 'std::process::spawn(); 7'; then
    cat "$work/errors"
    fail "expected a refusal of a program that starts another, at '$level'"
  fi
  for words in '`Command` starts another program' 'issue 91' 'std::process::spawn'; do
    grep -qF -- "$words" "$work/errors" || { cat "$work/errors"; fail "the refusal at '$level' lacks: $words"; }
  done
  [ ! -e "$work/app.verdict" ] || fail "an executable was written at '$level' for a program that starts another"
done
