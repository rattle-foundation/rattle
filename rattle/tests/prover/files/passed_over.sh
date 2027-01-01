#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# A theorem is about x86_64-linux. So a verdict for an ARM64 target says which files for that target it passed over,
# and one for x86_64-linux says nothing and writes the same bytes with those files and without them.
source "$(dirname "$0")/../steps.sh"
library=lib
failed=0

# run STEP CRATE OUTPUT ARGUMENT...
run() {
  "$RATTLE" "$1" --crate-name "$2" --library-crates "$library" --threads 8 --output "$3" "${@:4}"
}

proving() {
  run "$@" "${logic[@]}" --checked-logic "$work/lib.logic"
}

# prove FOLDER OPTION...
prove() {
  local lib=$1/src/lib/lib.rt
  run interface lib "$1/lib.interface" "$lib"
  run codegen-interface lib "$1/lib.codegen-interface" "$lib"
  proving contracts lib "$1/lib.contracts" "$lib" "${@:2}"
  proving theorem lib "$1/lib.theorem" "$lib" --then-typing --contracts "$1/lib.contracts" "${@:2}"
  proving theorem app "$1/app.theorem" "$1/src/app/app.rt" --interface "$1/lib.interface" \
    --codegen-interface "$1/lib.codegen-interface" --contracts "$1/lib.contracts" "${@:2}"
}

# says CASE FOLDER TARGET LINE...: what a verdict prints has to be these lines.
says() {
  proving verdict app "$work/app.$3" "$2/lib.theorem" "$2/app.theorem" --target "$3" 2> "$work/said"
  if ! diff <([ $# = 3 ] || printf '%s\n' "${@:4}") "$work/said"; then
    echo "WRONG NOTE $1"
    failed=1
  fi
}

code() {
  echo "note: the verdict covers this program's MIR, but no theorem covers the $1 code made from it"
}

passed() {
  echo "note: the theorems are about x86_64-linux, and so is this program's MIR; these files for $1 were not read:"
}

unknown() {
  echo "note: these theorems are \`--untracked\`, which records no sources, so nothing can tell which files for $1 they passed over:"
}

stops() {
  echo "note: a build of \`$1\` for $2 would stop, so there may be more files for $2 than are named here: $3"
}

unexpanded() {
  echo "note: \`$1\` has a macro call that a verdict can't expand, such as one of another crate's macro, so nothing here can tell whether it declares modules with files of their own"
}

run logic lib "$work/lib.logic" "${logic[@]}"
one=$work/one
mkdir -p "$one/src/lib" "$one/src/app/a"
echo '#[lang = "prelude"] pub mod prelude {} pub mod b;' > "$one/src/lib/lib.rt"
echo 'pub fn one() -> u8 { 1 }' > "$one/src/lib/b.rt"
echo 'mod a; mod r#mod; fn main() -> u8 { a::inner::value() }' > "$one/src/app/app.rt"
echo 'pub mod inner;' > "$one/src/app/a.rt"
echo 'pub fn unused() {}' > "$one/src/app/mod.rt"
echo 'pub fn value() -> u8 { lib::b::one() }' > "$one/src/app/a/inner.rt"

prove "$one"
says 'no such files' "$one" x86_64-linux
cp "$work/app.x86_64-linux" "$work/without"
says 'no such files' "$one" arm64-macos "$(code arm64-macos)"
says 'no such files' "$one" aarch64-linux "$(code aarch64-linux)"

# A root file is never replaced, and Windows's file is another target's.
for target in arm64-macos aarch64-linux; do
  for file in lib/b app/app app/a/inner; do
    echo 'this is no source' > "$one/src/$file.$target.rt"
  done
done
echo 'this is no source' > "$one/src/app/a.windows.rt"
echo 'this is no source' > "$one/src/app/a.arm64-macos.rt"
# The file of `r#mod` is no `mod.rs`, whose module has the folder's name.
echo 'this is no source' > "$one/src/app/mod.arm64-macos.rt"
echo 'this is no source' > "$one/src/app.arm64-macos.rt"
says 'x86-64' "$one" x86_64-linux
cmp "$work/app.x86_64-linux" "$work/without"
says 'macOS' "$one" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "    $one/src/lib/b.arm64-macos.rt" \
  "    $one/src/app/a.arm64-macos.rt" "    $one/src/app/a/inner.arm64-macos.rt" "    $one/src/app/mod.arm64-macos.rt"
says 'ARM64 Linux' "$one" aarch64-linux "$(code aarch64-linux)" "$(passed aarch64-linux)" \
  "    $one/src/lib/b.aarch64-linux.rt" "    $one/src/app/a/inner.aarch64-linux.rt" \
  "$(stops app aarch64-linux "there is no $one/src/app/a.aarch64-linux.rt, which this target needs, since the module has a file for another target: only \`x86_64-linux\` reads its plain \`.rt\` file")"

# The theorems record the same with the files as without them.
cp "$one/app.theorem" "$work/app.before"
prove "$one"
cmp "$one/app.theorem" "$work/app.before"

# A copy's own file counts too.
cp -R "$one" "$work/two"
rm "$one"/src/app/{a,mod}.arm64-macos.rt "$work/two/src/app/mod.arm64-macos.rt"
says 'a copy' "$work/two" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "    $one/src/lib/b.arm64-macos.rt" "    $work/two/src/lib/b.arm64-macos.rt" \
  "    $one/src/app/a/inner.arm64-macos.rt" "    $work/two/src/app/a.arm64-macos.rt" \
  "    $work/two/src/app/a/inner.arm64-macos.rt"

# Submodules that only the target's own file declares, and what those declare, in a crate of the library too. None is
# named for the target, so only the crate's modules tell. A `.rs` file can ask for one by a condition.
three=$work/three
mkdir -p "$three"/src/{lib,app}
echo '#[lang = "prelude"] pub mod prelude {} pub mod b;' > "$three/src/lib/lib.rt"
echo 'pub fn one() -> u8 { 1 }' > "$three/src/lib/b.rt"
echo 'mod a; mod c; fn main() -> u8 { a::value() }' > "$three/src/app/app.rt"
echo 'pub fn value() -> u8 { lib::b::one() }' > "$three/src/app/a.rt"
echo '#[cfg(target_os = "macos")] mod only_mac;' > "$three/src/app/c.rs"
prove "$three"
mkdir -p "$three"/src/app/{a/child,c} "$three/src/lib/b"
for target in arm64-macos aarch64-linux; do
  echo 'mod low; pub fn one() -> u8 { 2 }' > "$three/src/lib/b.$target.rt"
  echo 'mod child; pub fn value() -> u8 { child::deep::value() }' > "$three/src/app/a.$target.rt"
done
echo > "$three/src/lib/b/low.rt"
echo 'pub mod deep;' > "$three/src/app/a/child.rt"
echo 'pub fn value() -> u8 { 3 }' | tee "$three/src/app/a/child/deep.rt" > "$three/src/app/a/child/deep.arm64-macos.rt"
echo 'pub fn value() -> u8 { 3 }' > "$three/src/app/a/child/deep.aarch64-linux.rt"
echo > "$three/src/app/c/only_mac.rs"
# under TREE FILE...
under() {
  local file
  for file in "${@:2}"; do echo "    $1/src/$file"; done
}
own_children() {
  echo "$1/b.$2.rt" "$1/b/low.rt"
}
mac=(app/a.arm64-macos.rt app/a/child.rt app/a/child/deep.arm64-macos.rt app/c/only_mac.rs)
linux=(app/a.aarch64-linux.rt app/a/child.rt app/a/child/deep.aarch64-linux.rt)
says 'children, x86-64' "$three" x86_64-linux
says 'children, macOS' "$three" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "$(under "$three" $(own_children lib arm64-macos) "${mac[@]}")"
says 'children, ARM64 Linux' "$three" aarch64-linux "$(code aarch64-linux)" "$(passed aarch64-linux)" \
  "$(under "$three" $(own_children lib aarch64-linux) "${linux[@]}")"

# Beside a copy that has its sources, both count, and beside one with none only the original's.
cp -R "$three" "$work/four"
rm -r "$three"/src/{app/a,lib/b}{,.arm64-macos.rt,.aarch64-linux.rt}
says 'children of a copy' "$work/four" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "$(under "$work/four" $(own_children lib arm64-macos))" "$(under "$three" app/c/only_mac.rs)" "$(under "$work/four" "${mac[@]}")"
mkdir "$work/alone"
cp "$work"/four/*.theorem "$work/alone"
says 'a theorem alone' "$work/alone" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "$(under "$three" app/c/only_mac.rs)"

# A crate that doesn't load for the target may have more files, so the note says why. The verdict stands.
echo 'mod child;' > "$three/src/app/a.aarch64-linux.rt"
says 'no file for a child' "$work/four" aarch64-linux "$(code aarch64-linux)" "$(passed aarch64-linux)" \
  "$(under "$work/four" $(own_children lib aarch64-linux))" \
  "$(under "$three" app/a.aarch64-linux.rt)" "$(under "$work/four" "${linux[@]}")" \
  "$(stops app aarch64-linux "can't read $three/src/app/a/child.rt: No such file or directory (os error 2)")"
rm "$three/src/app/a.aarch64-linux.rt"
echo > "$work/four/src/app/a.macos.rt"
says 'a wrong word' "$work/four" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "$(under "$work/four" $(own_children lib arm64-macos))" "$(under "$three" app/c/only_mac.rs)" \
  "$(under "$work/four" app/a.arm64-macos.rt)" \
  "$(stops app arm64-macos "no target reads $work/four/src/app/a.macos.rt: for this target the module's file is $work/four/src/app/a.arm64-macos.rt")"

# What decides is whether the target's crate has the file, not whether the theorem's step read it: that step reads the file of
# each `mod name;` in a macro's text, and of a module that leaves itself out. All of these are there before the proof.
five=$work/five
mkdir -p "$five"/src/{lib,app/c}
cp "$one"/src/lib/{lib,b}.rt "$five/src/lib"
echo 'mod a; mod c; fn main() -> u8 { a::value() }' > "$five/src/app/app.rt"
echo 'pub fn value() -> u8 { lib::b::one() }' > "$five/src/app/a.rt"
cat > "$five/src/app/c.rs" << 'END'
macro_rules! pick { ($($it:item)*) => { $($it)* } }
macro_rules! declare { ($name:ident) => { mod $name; } }
macro_rules! unused { () => { mod never; } }
pick! {
    #[cfg(target_os = "macos")] mod mac;
    #[cfg(not(target_os = "macos"))] mod other;
    #[cfg(windows)] mod win;
    mod both;
}
#[cfg(target_os = "macos")] declare!(asked);
mod left;
END
for file in mac other win both asked never; do echo 'pub fn value() -> u8 { 5 }' > "$five/src/app/c/$file.rs"; done
echo '#![cfg(target_os = "macos")] pub fn value() -> u8 { 5 }' > "$five/src/app/c/left.rs"
echo 'some text' > "$five/src/app/text.txt"
echo 'bytes' > "$five/src/app/bytes.bin"
for target in arm64-macos aarch64-linux; do
  echo 'const TEXT: &str = include_str!("text.txt"); const BYTES: &[u8] = include_bytes!("bytes.bin"); pub fn value() -> u8 { 5 }' > "$five/src/app/a.$target.rt"
done
prove "$five"
says 'macros, x86-64' "$five" x86_64-linux
says 'macros, macOS' "$five" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "$(under "$five" app/{a.arm64-macos.rt,bytes.bin,c/asked.rs,c/left.rs,c/mac.rs,text.txt})"
says 'macros, ARM64 Linux' "$five" aarch64-linux "$(code aarch64-linux)" "$(passed aarch64-linux)" \
  "$(under "$five" app/{a.aarch64-linux.rt,bytes.bin,text.txt})"

# A macro of another crate isn't expanded, and only a macro call in the place of an item of a `.rs` file can declare a module
# with a file. The line for that names the crate, also if no file is named. A condition that leaves the call out for both
# targets leaves out the line.
seven=$work/seven
mkdir -p "$seven"/src/{lib,app/c}
echo '#[lang = "prelude"] pub mod prelude {} pub mod b;' > "$seven/src/lib/lib.rt"
echo '#[macro_export] macro_rules! pick { ($($it:item)*) => { $($it)* } } #[macro_export] macro_rules! two { () => { 2 } } pub fn one() -> u8 { 1 }' > "$seven/src/lib/b.rs"
echo 'mod a; mod c; fn main() -> u8 { a::value() }' > "$seven/src/app/app.rt"
echo 'pub fn value() -> u8 { lib::b::one() }' > "$seven/src/app/a.rt"
for file in mac both; do echo 'pub fn value() -> u8 { 5 }' > "$seven/src/app/c/$file.rs"; done
both='lib::pick! { #[cfg(target_os = "macos")] mod mac; mod both; }'
# call CASE TEXT LINE...: the crate `app` with this text in a `.rs` file, and what a verdict for macOS says after its first line.
call() {
  echo "$2" > "$seven/src/app/c.rs"
  prove "$seven"
  says "$1, x86-64" "$seven" x86_64-linux
  says "$1, macOS" "$seven" arm64-macos "$(code arm64-macos)" "${@:3}"
}
call 'no macro of another crate as an item' '#[cfg(windows)] lib::pick! { mod win; } const TWO: u8 = lib::two!(); pub fn two() -> u8 { lib::two!() }'
call 'a macro of another crate' "$both" "$(unexpanded app)"
call 'an import of it' "use lib::pick; mod inner { crate::c::pick! { pub fn value() -> u8 { 5 } } }" "$(unexpanded app)"
call 'in what an own macro writes' "macro_rules! own { () => { lib::pick! { pub fn value() -> u8 { 5 } } } } own!();" "$(unexpanded app)"
call 'for x86_64-linux alone' "#[cfg(target_os = \"linux\")] $both" "$(unexpanded app)"
# In a `.rt` file a `build` refuses such a module, whatever the crate's `.rs` files call.
echo 'lib::pick! { pub fn value() -> u8 { 5 } } macro_rules! own { () => { lib::pick! { fn inner() {} } } } own!();' > "$seven/src/app/a.rt"
call 'in a .rt file' 'macro_rules! own { () => { pub fn value() -> u8 { 5 } } } own!();'
call 'in both' "$both" "$(unexpanded app)"
echo 'pub fn value() -> u8 { lib::b::one() }' > "$seven/src/app/a.rt"
echo 'pub fn value() -> u8 { 5 }' > "$seven/src/app/a.arm64-macos.rt"
call 'with a file' "#[cfg(target_os = \"macos\")] $both" "$(passed arm64-macos)" "    $seven/src/app/a.arm64-macos.rt" "$(unexpanded app)"
# Once for a crate, though the copy has one too.
cp -R "$seven" "$work/eight"
rm "$seven/src/app/a.arm64-macos.rt"
says 'a copy with a macro of another crate' "$work/eight" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "    $work/eight/src/app/a.arm64-macos.rt" "$(unexpanded app)"

# A verdict with foreign code writes its program in another way, and has the same note after its list of axioms.
six=$work/six
mkdir -p "$six"/src/{lib,app}
echo '#[lang = "prelude"] pub mod prelude {} #[lang = "option"] pub enum Option<T> { None, Some(T) }' > "$six/src/lib/lib.rt"
echo 'mod a; unsafe extern "C" { safe fn htonl(x: u32) -> u32; } fn main() -> u8 { let _any = htonl(1); a::value() }' > "$six/src/app/app.rt"
echo 'pub fn value() -> u8 { 1 }' > "$six/src/app/a.rt"
prove "$six"
for target in arm64-macos aarch64-linux; do
  echo 'pub fn value() -> u8 { 2 }' > "$six/src/app/a.$target.rt"
  proving verdict app "$work/app.$target" "$six/lib.theorem" "$six/app.theorem" --target $target --axiom app \
    --image "$work/image" 2> "$work/said"
  grep -q '^axiom app::htonl' "$work/said"
  printf '%s\n' "$(code $target)" "$(passed $target)" "    $six/src/app/a.$target.rt" > "$work/expected"
  if ! tail -n 3 "$work/said" | diff "$work/expected" -; then
    echo "WRONG NOTE foreign code, $target"
    failed=1
  fi
done

prove "$one" --untracked
says 'untracked' "$one" x86_64-linux
for target in arm64-macos aarch64-linux; do
  says 'untracked' "$one" $target "$(code $target)" "$(unknown $target)" "    $one/lib.theorem" "    $one/app.theorem"
done
# Only one of them.
prove "$one"
proving theorem app "$one/app.theorem" "$one/src/app/app.rt" --interface "$one/lib.interface" \
  --codegen-interface "$one/lib.codegen-interface" --contracts "$one/lib.contracts" --untracked
says 'one untracked' "$one" aarch64-linux "$(code aarch64-linux)" "$(passed aarch64-linux)" \
  "    $one/src/lib/b.aarch64-linux.rt" "$(unknown aarch64-linux)" "    $one/app.theorem"

# Only the app theorem keeps tests. A verdict-wide switch would also name the library's file.
mixed=$work/mixed
mkdir -p "$mixed/src/lib/probe" "$mixed/src/app/probe/included"
echo '#[lang = "prelude"] pub mod prelude {} mod probe;' > "$mixed/src/lib/lib.rt"
echo '#[cfg(all(test, target_os = "macos"))] mod unwanted;' > "$mixed/src/lib/probe.rs"
echo 'pub fn unused() {}' > "$mixed/src/lib/probe/unwanted.rs"
echo 'mod probe; fn main() -> u8 { 42 }' > "$mixed/src/app/app.rt"
echo '#[cfg(test)] mod included;' > "$mixed/src/app/probe.rs"
echo '#[test] fn basic() {} #[cfg(target_os = "macos")] mod native;' > "$mixed/src/app/probe/included.rs"
echo '#[test] fn only_on_target() {}' > "$mixed/src/app/probe/included/native.rs"
prove "$mixed"
says 'ordinary app' "$mixed" arm64-macos "$(code arm64-macos)"
proving theorem app "$mixed/app.theorem" "$mixed/src/app/app.rt" --tests \
  --interface "$mixed/lib.interface" --codegen-interface "$mixed/lib.codegen-interface" \
  --contracts "$mixed/lib.contracts"
test -s "$mixed/app.theorem"
says 'test app, ordinary dependency' "$mixed" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "    $mixed/src/app/probe/included/native.rs"
says 'test app on Linux' "$mixed" x86_64-linux

# Switch the two modes. Only the library's test subtree should now be visited.
echo '#[test] fn basic() {}' >> "$mixed/src/lib/probe.rs"
run interface lib "$mixed/lib.interface" "$mixed/src/lib/lib.rt" --tests
run codegen-interface lib "$mixed/lib.codegen-interface" "$mixed/src/lib/lib.rt" --tests
proving contracts lib "$mixed/lib.contracts" "$mixed/src/lib/lib.rt" --tests
proving theorem lib "$mixed/lib.theorem" "$mixed/src/lib/lib.rt" --then-typing --contracts "$mixed/lib.contracts" --tests
proving theorem app "$mixed/app.theorem" "$mixed/src/app/app.rt" --interface "$mixed/lib.interface" \
  --codegen-interface "$mixed/lib.codegen-interface" --contracts "$mixed/lib.contracts"
says 'ordinary app, test dependency' "$mixed" arm64-macos "$(code arm64-macos)" "$(passed arm64-macos)" \
  "    $mixed/src/lib/probe/unwanted.rs"
says 'ordinary app, test dependency on Linux' "$mixed" x86_64-linux

exit $failed
