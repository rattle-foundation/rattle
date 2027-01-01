#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Checks that no step but the verdict writes an executable, unless it is given --unproved.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/src/lib.rt")
mkdir -p "$1"
cd "$1"

# step STEP CRATE ARGUMENT...
step() {
    "$rattle" "$1" --crate-name "$2" --library-crates core --output "$2.$1" "${@:3}"
}

# refuses MESSAGE STEP ARGUMENT...
refuses() {
    ! step "$2" app "${@:3}" 2> errors && grep -qF "$1" errors || { echo "$2 should say: $1"; cat errors; exit 1; }
    [[ ! -e app.$2 ]]
}

# needs_flag STEP ARGUMENT...
needs_flag() {
    refuses 'needs `--unproved`' "$@"
    step "$1" app --unproved "${@:2}"
    [[ -x app.$1 ]]
}

echo 'fn main() -> u8 { 7 }' > app.rt
step interface core "$core"
step codegen-interface core "$core"
step object core --baseline "$core"
step object app --baseline --interface core.interface --codegen-interface core.codegen-interface app.rt

needs_flag build "core=$core" app=app.rt,core
needs_flag link {core,app}.object

# Only the build says which crates are the library's.
echo '#[lang = "prelude"] mod prelude {}' > prelude.rt
refuses 'only a crate in `--library-crates`' interface prelude.rt
rm app.build
for name in core os access heap global alloc std; do
    refuses 'only a crate in `--library-crates`' build --unproved --library-crates other "$name=app.rt" app=app.rt,$name
    refuses 'only a crate in `--library-crates`' interface --library-crates other --crate-name $name app.rt
done

# The flag can't skip a verdict.
refuses 'takes `--unproved`' verdict --unproved

# No verdict rests on what an earlier build left in memory.
refuses 'needs `--unproved`' build --incremental
refuses 'takes `--incremental`' verdict --incremental

# The usage is no error, if it is asked for.
"$rattle" --help 2> errors | grep -q '^usage'
[[ ! -s errors ]]

# Even --help needs the compiler's first thread. Linux doesn't enforce this limit for root.
if (( UID != 0 )); then
    status=0
    (ulimit -Su 0 && exec "$rattle" --help) > out 2> errors || status=$?
    [[ $status == 1 && ! -s out ]]
    grep -qF "error: can't start a thread" errors
    grep -qF 'ulimit -u' errors
    grep -qF 'ulimit -v' errors
fi

# `--print` answers a question about the compiler, and runs no step.
says() {
    diff - <("$rattle" --print "$@" 2>&1)
}
says target-list << 'END'
x86_64-linux
x86_64-windows
arm64-macos
aarch64-linux
arm64-linux
END
says compiler-path <<< "$(realpath "$rattle")"
says cfg --crate-name app --feature app/fast --feature other/slow --no-debug-assertions app --tests << 'END'
feature="fast"
panic="abort"
target_abi=""
target_arch="x86_64"
target_endian="little"
target_env=""
target_family="unix"
target_has_atomic="16"
target_has_atomic="32"
target_has_atomic="64"
target_has_atomic="8"
target_has_atomic="ptr"
target_os="linux"
target_pointer_width="64"
target_vendor="unknown"
test
unix
END
"$rattle" --print cfg | grep -qx debug_assertions
"$rattle" --print cfg --target arm64-macos | grep -qx 'target_os="macos"'
diff <("$rattle" --print cfg) <("$rattle" --print cfg --target x86_64-linux)
says cfg --target x86_64-windows << 'END'
debug_assertions
panic="abort"
target_abi=""
target_arch="x86_64"
target_endian="little"
target_env="msvc"
target_family="windows"
target_has_atomic="16"
target_has_atomic="32"
target_has_atomic="64"
target_has_atomic="8"
target_has_atomic="ptr"
target_os="windows"
target_pointer_width="64"
target_vendor="pc"
windows
END
says cfg --target plan9 <<< "error: unknown target \`plan9\`"
says cfg --target arm64-windows <<< "error: unknown target \`arm64-windows\`"
says sysroot <<< "error: \`--print\` takes \`target-list\`, \`cfg\` or \`compiler-path\`, and not \`sysroot\`"
says target-list --tests <<< "error: this \`--print\` doesn't take \`--tests\`"
says cfg --feature app/fast <<< "error: this option names a crate, so it needs \`--crate-name\`"
for name in $("$rattle" --print target-list); do
    case $name in
    arm64-macos | aarch64-linux | arm64-linux)
        # The steps that read source and write no code and no proof take these, for `cfg` and the target's files. Any
        # other that makes no ARM64 code would write the x86-64 result.
        mkdir -p arm64 && pushd arm64 > /dev/null
        for step in object export imports interpret logic contracts theorem typing; do
            refuses 'take an ARM64 `--target`' "$step" --target "$name" "$core"
        done
        refuses 'take an ARM64 `--target`' object --baseline --target "$name" "$core"
        echo 'fn main() -> u8 { 7 } #[cfg(test)] mod tests { #[test] fn holds() {} }' > tested.rt
        for step in interface codegen-interface shims mir bodies expand lint test-list contract-list; do
            step "$step" tested --tests --target "$name" --interface ../core.interface --codegen-interface ../core.codegen-interface tested.rt
        done
        refuses 'take an ARM64 `--target`' link --unproved --target "$name" "$core"
        # Once a module has a file for an ARM64 target, a target with none is refused, and the file is named.
        echo 'mod own; fn main() -> u8 { own::VALUE }' > needs.rt
        echo 'pub const VALUE: u8 = 7;' > own.rt
        if [[ $name == arm64-macos ]]; then has=aarch64-linux lacks=arm64-macos; else has=arm64-macos lacks=aarch64-linux; fi
        # If it has no other file than the target's, only that target reads it. `lint` is what `cargo rattle check` runs.
        mkdir -p alone
        cp needs.rt alone/needs.rt
        cp own.rt "alone/own.$lacks.rt"
        step lint alone --target "$name" --interface ../core.interface alone/needs.rt
        refuses "own.rt" lint --interface ../core.interface alone/needs.rt
        rm -f own.*.rt
        cp own.rt "own.$has.rt"
        refuses "there is no ./own.$lacks.rt, which this target needs" expand --target "$name" --interface ../core.interface needs.rt
        # So is one that only a macro leads to, and a file whose word means the target but is no file's word.
        echo 'macro_rules! m { () => { mod own; } } m!(); fn main() -> u8 { own::VALUE }' > needs.rs
        refuses "there is no ./own.$lacks.rt, which this target needs" expand --target "$name" --interface ../core.interface needs.rs
        if [[ $name == arm64-macos ]]; then wrong=macos; else wrong=arm64-linux; fi
        cp own.rt "own.$wrong.rt"
        refuses "no target reads ./own.$wrong.rt: for this target the module's file is ./own.$lacks.rt" expand --target "$name" --interface ../core.interface needs.rt
        popd > /dev/null
        ;;
    *)
        "$rattle" interface --target "$name" --crate-name core --library-crates core --output "$name.interface" "$core"
        ;;
    esac
done

# An option that would do nothing is refused.
for option in --sliced '--axiom Prim.Axiom.lem' '--interface core.interface' '--antt Lib.antt=x'; do
    refuses "doesn't take" build --unproved $option "core=$core" app=app.rt,core
done
for option in '--feature ap/x' '--env ap/X=1' '--no-debug-assertions ap' '--edition ap/2021'; do
    refuses "isn't a crate of this build" build --unproved $option "core=$core" app=app.rt,core
done
refuses "expected CRATE/YEAR" build --unproved --edition app/2016 "core=$core" app=app.rt,core

# Before 2024 the guard outlasts the variable that it borrows.
cat > late.rs << 'END'
struct Guard<'a>(&'a u8);
impl Drop for Guard<'_> {
    fn drop(&mut self) {}
}
fn main() -> u8 {
    let variable = 7;
    *Guard(&variable).0
}
END
refuses "doesn't live long enough" build --unproved --edition app/2021 "core=$core" app=late.rs,core
step build late --unproved --edition late/2024 "core=$core" late=late.rs,core

for name in '' _ 1a self crate super extern; do
    refuses 'crate' build --unproved "core=$core" "$name=app.rt,core" app=app.rt,core
done

# An output that names another file of the step is left alone.
cp core.codegen-interface core.rtc
refuses 'would overwrite' interface --codegen-interface core.rtc --codegen-output core.rtc app.rt
refuses 'would overwrite' logic --logic-hashes core.rtc --output core.rtc
refuses 'both outputs' interface --codegen-output core.rtc --output core.rtc app.rt
refuses 'both outputs' bodies --export-output app.rtg --output app.rtg app.rt
refuses 'would overwrite' bodies --interface app.rtg --export-output app.rtg app.rt
rm app.object
refuses 'would overwrite' object -O3 --profile core.rtc --output core.rtc app.rt
cmp core.rtc core.codegen-interface

# An input whose name is that of the output, also where only an option of the theorem names it.
for option in --antt --spec; do
    echo mine > kept.txt
    ! "$rattle" theorem --crate-name app --library-crates core --output kept.txt "$option" app=kept.txt app.rt 2> errors
    grep -qF 'would overwrite' errors
    [[ $(< kept.txt) == mine ]]
done

# A file that rattle didn't write is not removed for having a name that a step would write or remove.
echo mine > app.build.axioms
! step build app --unproved "core=$core" app=app.rt,core 2> errors
grep -qF "isn't a file that rattle wrote" errors
[[ $(< app.build.axioms) == mine ]]
rm app.build.axioms
echo mine > app.build.partial
! step build app --unproved --incremental "core=$core" app=app.rt,core 2> errors
grep -qF "isn't a file that rattle wrote" errors
[[ $(< app.build.partial) == mine ]]
rm app.build.partial
# The .partial of an incremental build that was stopped is rattle's own, and the next build takes it.
cp app.rt app.good
mkfifo lines
"$rattle" build --crate-name app --library-crates core --output app.build --unproved --incremental \
    "core=$core" app=app.rt,core < lines > rounds 2>&1 &
exec 3> lines
until grep -qx ok rounds; do sleep 0.1; done
echo 'fn main() -> u8 { in_the_second_round }' > app.rt
echo >&3
until grep -q in_the_second_round rounds; do sleep 0.1; done
kill -9 $!
wait $! || true
exec 3>&-
[[ -e app.build.partial && ! -e app.build ]]
mv app.good app.rt
step build app --unproved --incremental "core=$core" app=app.rt,core < /dev/null
[[ -x app.build && ! -e app.build.partial ]]
rm app.build lines rounds
# What an earlier run left is removed as before, also a list of an earlier release, which begins with its heading.
for start in 'executable: 1 bytes' \
    "this verdict is conditional: the program's MIR keeps \`main\`'s contract if these axioms hold" \
    'this verdict is conditional: its proofs may use these axioms'; do
    printf '%s\n' "$start" > app.build.axioms
    step build app --unproved "core=$core" app=app.rt,core
    [[ -x app.build && ! -e app.build.axioms ]]
    rm app.build
done

# The first crate with an error is the one that is reported, on any number of threads.
echo 'pub fn f() -> u8 { in_a_body }' > a.rt
echo 'pub fn g() -> InAnInterface { 2 }' > b.rt
echo 'mod missing;' > c.rt
for threads in 1 4; do
    refuses 'in_a_body' build --unproved --threads $threads "core=$core" a=a.rt,core b=b.rt,core c=c.rt,core app=app.rt,core,a,b,c
    refuses 'InAnInterface' build --unproved --threads $threads "core=$core" b=b.rt,core c=c.rt,core a=a.rt,core app=app.rt,core,a,b,c
done
