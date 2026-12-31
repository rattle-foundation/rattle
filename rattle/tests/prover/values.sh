#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that a refused goal is told with values at which it fails, in the words of the author's code, and that a goal
# with no such values is told with none.
source "$(dirname "$0")/steps.sh"
library=core

proving_step() {
  step "$@" "${logic[@]}" --checked-logic "$work/core.logic"
}

core=$(dirname "$0")/../../library/core
step logic core "${logic[@]}"
step interface core "$core/src/lib.rt"
proving_step contracts core "$core/src/lib.rt" $(find -L "$core/specs" -name '*.antt' -printf '--antt %P=%p\n') \
  $(find -L "$core/proofs" -path '*/proofs/Impls*.antt' -printf '--antt ../proofs/%P=%p\n')

printf '%s\n' 'from RattleGenerated.Prelude use ThisTarget' 'mod proofs ⦃this_target : ThisTarget⦄ where' \
  'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic' > "$work/Lib.antt"
cat > "$work/Invariants.antt" << 'END'
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where
from Rattle.app.crate.given use position-given
from Prim.Native.Nat use ◌-◌
from std.Path use ◌≡◌
abbrev pub position {𝓁} : position-given {𝓁, _}
position = record { loop-i = λ st. st.now.i ≡ st.args.now.i; loop-i-measure = λ st. st.now.i - st.i }
END

cat > "$work/app.rt" << 'END'
#![total]
ghost { from native.List use get_elem? };

#[derive(Clone, Copy)] struct Point { x: u8, y: i16 }
#[derive(Clone, Copy)] enum Shape { Dot, Line(u32), Oblong { width: u32, height: i32 } }
#[derive(Clone, Copy)] struct Clock { now: u64, end: u64 }
#[derive(Clone, Copy)] struct Cursor { i: u8 }

fn number(a: usize) -> usize requires { 2 < a } requires { a < 4 } ensures { result ≡ a } { a + 1 }
fn option(o: Option<u32>) -> u32 ensures { o ≡ Some result } { match o { Some(x) => x, None => 0 } }
fn list(v: &[u32]) -> u32 requires { 1 < length v.now } ensures { get_elem? v.now 0 ≡ Some result } { v[1] }
fn array(a: [u8; 3]) -> u8 ensures { get_elem? a 0 ≡ Some result } { a[2] }
fn larger(a: f64, b: f64) -> f64 ensures { result ≡ a } { if a < b { b } else { a } }
fn below(a: f64) -> bool ensures { result ≡ false } { a < 1.5 }
fn variant(s: Shape) -> u32 ensures { result ≡ 0 } {
    match s { Shape::Dot => 0, Shape::Line(n) => n, Shape::Oblong { width, height } => width }
}
fn field(p: Point) -> i16 ensures { result ≡ pos 3 } { p.y }
fn changed(x: &mut u8, p: (u8, bool)) ensures { x.new ≡ x.old } { *x = p.0; }
fn whole(p: Point, q: Point) ensures { p ≡ q } {}
fn behind(x: &u32) -> u32 { *x + 1 }
fn clock(c: Clock) ensures { c.now ≡ 0 } {}
fn position(now: Cursor) -> u8 requires { now.i ≡ 9 } ensures { result ≡ now.i } {
    let mut i = 0;
    while i < now.i { i += 1; }
    i
}
macro_rules! declare { () => { fn declared(count: u8) -> u8 { count + 1 } }; }
declare!();
fn unknown() ensures { (i : ℕ) → i * i ≡ 2 → ⊥ } {}
END

fails proving_step theorem app --interface "$work/core.interface" --contracts "$work/core.contracts" \
  --antt "Lib.antt=$work/Lib.antt" --antt "Invariants.antt=$work/Invariants.antt" "$work/app.rt" || { echo "expected a refusal"; cat "$work/errors"; exit 1; }

# Each function's name, and the values that its goal is told with.
sed -nE 's/^error: `([a-z]+)` has goals .*/\1/p; s/^ *-- all that is known holds, and the goal fails, at /  /p' \
  "$work/errors" > "$work/values"

# A crate that leaves a 32-bit target open has to hold there too.
diff "$work/values" - << 'END' || { cat "$work/errors"; exit 1; }
number
  a = 3, usize::BITS = 32
option
  o = None, result = 0
list
  v.now = [2, 0], result = 0, usize::BITS = 32
array
  a = [2, 0, 0], result = 0, usize::BITS = 32
larger
  a = -inf, b = inf, result = inf
below
  a = -inf
variant
  s = Line(1), result = 1
field
  p.y = 0, p.x = 0
changed
  x.new = 1, x.old = 0, p.0 = 1
whole
  p.y = 0, q.y = 1, p.x = 0, q.x = 0
behind
  x.now = 4294967295
clock
  c.now = 1, c.end = 0
position
  args.now.i = 9, result = 10
unknown
declared
  count! = 255
END
