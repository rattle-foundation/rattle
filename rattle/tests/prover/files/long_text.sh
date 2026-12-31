#!/bin/bash
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# A text of one megabyte proves, in its own crate and in one that uses it, and one byte more is refused with advice.
# A proof has sixteen bytes of a text in one number, so it is also tested that each byte keeps its place.
source "$(dirname "$0")/../steps.sh"
library=std

proving_step() {
  step "$@" "${logic[@]}" --checked-logic "$work/std.logic" --untracked
}

# text BYTES: lines that all differ
text() {
  awk -v left="$1" 'BEGIN {
    while (left) {
      line = "row " ++row ": size " (row * 7919) % 104729 ", <b>" (row * 31) % 977 "</b>. "
      if (length(line) > left) line = sprintf("%" left "s", "")
      printf "%s", line
      left -= length(line)
    }
  }'
}

# prove CRATE DEPENDENCY...: from $work/CRATE.rt
prove() {
  local crate=$1 name interfaces=() contracts=()
  local source=$work/$crate.rt specs=()
  [ "$crate" != std ] || specs=(--antt "Lib.antt=$work/specs.antt")
  for name in "${@:2}"; do
    interfaces+=(--interface "$work/$name.interface")
    contracts+=(--contracts "$work/$name.contracts")
  done
  step interface "$crate" "$source" "${interfaces[@]}" &&
    proving_step contracts "$crate" "$source" "${interfaces[@]}" "${contracts[@]}" "${specs[@]}" &&
    proving_step theorem "$crate" "$source" "${interfaces[@]}" "${contracts[@]}" --contracts "$work/$crate.contracts" \
      --antt "Lib.antt=$work/Lib.antt"
}

# types CRATE DEPENDENCY...: the check of the types of its MIR
types() {
  local name inputs=()
  for name in "${@:2}"; do inputs+=(--contracts "$work/$name.contracts"); done
  proving_step typing "$1" "${inputs[@]}" "$work/$1.theorem"
}

# refused MESSAGE COMMAND...
refused() {
  if ! fails "${@:2}" || ! grep -qF -- "$1" "$work/errors"; then
    echo "expected the refusal: $1"
    cut -c1-300 "$work/errors"
    exit 1
  fi
}

step logic std "${logic[@]}"
echo 'pub from native.List use lengths as default_tactic' > "$work/Lib.antt"
cat > "$work/specs.antt" << END
mod specs where
from Prim.Native.Nat use ℕ
from native.Bool use eqb, ltb
from std.Bool use Bool, false, not, true, ◌&&◌
from std.List use List, [], ◌∷◌
abbrev pub are_ascii : List ℕ → Bool
are_ascii [] = true
are_ascii (byte ∷ rest) = ltb byte 128 && are_ascii rest
abbrev pub is_terminated : List ℕ → Bool
is_terminated [] = false
is_terminated (last ∷ []) = eqb last 0
is_terminated (byte ∷ rest) = not (eqb byte 0) && is_terminated rest
END
# All of core would take long. The compiler knows a string's invariant by its name.
cat > "$work/std.rt" << END
#[lang = "prelude"] pub mod prelude {}
#[lang = "copy"] pub trait Copy {}
#[lang = "non_null"] pub struct NonNull<T>;
impl<T> Copy for NonNull<T> {}
#[lang = "ref_slice"] pub struct RefSlice<'a, T> { start: NonNull<T>, len: usize }
impl<T> Copy for RefSlice<'_, T> {}
#[lang = "ref_str"] pub struct RefStr<'a> { bytes: &'a [u8], ghost is_utf8: { specs.are_ascii bytes.now ≡ true } }
impl Copy for RefStr<'_> {}
#[lang = "ref_c_str"]
pub struct RefCStr<'a> { bytes: &'a [u8], ghost is_terminated: { specs.is_terminated bytes.now ≡ true } }
impl Copy for RefCStr<'_> {}
END
prove std

# So many bytes that one number takes all, all but one, or all and one more. Each byte is proved by its place.
for bytes in abcdefghijklmno abcdefghijklmnop abcdefghijklmnopq; do
  {
    echo "const TABLE: &[u8; ${#bytes}] = b\"$bytes\";"
    for ((i = 0; i < ${#bytes}; i++)); do
      echo "pub fn at_$i() -> u8 ensures { result ≡ $((97 + i)) } { TABLE[$i] }"
    done
  } > "$work/short.rt"
  prove short std
  types short std
  for i in 7 $((${#bytes} - 1)); do
    sed "s/result ≡ $((97 + i)) /result ≡ $((96 + i)) /" "$work/short.rt" > "$work/wrong.rt"
    refused "at_$i" prove wrong std
  done
done

echo "pub const TEXT: &[u8; 1048576] = b\"$(text 1048576)\";
pub fn page() -> &'static [u8; 1048576] { TEXT }" > "$work/long.rt"
prove long std
types long std

echo "pub fn page() -> &'static [u8; 1048576] { long::TEXT }" > "$work/app.rt"
prove app std long
types app std long

echo "pub const TEXT: &[u8; 1048577] = b\"$(text 1048577)\";
pub fn page() -> &'static [u8; 1048577] { TEXT }" > "$work/over.rt"
refused 'at most 1,048,576 bytes in a string' prove over std

# A static that holds a string says of it that it is UTF-8, or that a C string ends at its only zero. A proof writes
# out up to 9,999 bytes for that, and has the checker read more from the MIR. A C string's zero is one of them.
for length in 9999 10000; do
  text=$(text "$length")
  echo "ghost { from native.List use get_elem? };
ghost { from std.Option use some };
pub struct Page { pub title: &'static str, pub size: u16 }
pub static TEXT: &str = \"$text\";
static PAGE: Page = Page { title: \"$text\", size: 7 };
static PAGES: [&str; 3] = [\"$text\", \"short\", \"${text%?}!\"];
static NAME: std::RefCStr<'static> = c\"${text%?}\";
pub fn text() -> &'static str ensures { get_elem? result.bytes.now 0 ≡ some 114 } { TEXT }
pub fn page() -> &'static Page ensures { result.now.size ≡ 7 } { &PAGE }
pub fn last() -> &'static str ensures { get_elem? result.bytes.now $((length - 1)) ≡ some 33 } { PAGES[2] }
pub fn name() -> std::RefCStr<'static> { NAME }" > "$work/held.rt"
  prove held std
  types held std
  sed 's/some 114/some 115/' "$work/held.rt" > "$work/wrong.rt"
  refused "text-returns-goal" prove wrong std
  # Same length and same prefix, but the last byte of PAGES[0] is not '!'.
  sed 's/PAGES\[2\]/PAGES[0]/' "$work/held.rt" > "$work/wrong.rt"
  refused "last-returns-goal" prove wrong std
done

echo "pub static TEXT: &str = \"$(text 1048576)\";
pub fn page() -> &'static str { TEXT }" > "$work/long_static.rt"
prove long_static std
types long_static std

echo "pub fn page() -> &'static str { long_static::page() }" > "$work/app_static.rt"
prove app_static std long_static
types app_static std long_static

echo "pub static TEXT: &str = \"$(text 1048577)\";
pub fn page() -> &'static str { TEXT }" > "$work/over_static.rt"
refused 'at most 1,048,576 bytes in a string' prove over_static std
