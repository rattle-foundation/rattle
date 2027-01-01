#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that `--target x86_64-windows` lets a file NAME.windows.rt stand in for NAME.rt, that the default target
# reads what it always read, and that a step which makes or checks a proof refuses the target, and the interfaces made
# for it or for an ARM64 target.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/src/lib.rt")
mkdir -p "$1"/{plain,twin}
cd "$1"

# step STEP CRATE ARGUMENT...
step() {
    "$rattle" "$1" --crate-name "$2" --library-crates core --output "$2.$1" "${@:3}"
}

# refuses MESSAGE STEP ARGUMENT...
refuses() {
    ! step "$2" app "${@:3}" 2> errors && grep -qF "$1" errors || { echo "$2 should say: $1"; cat errors; exit 1; }
}

step interface core "$core"
step codegen-interface core "$core"
below=(--interface ../core.interface --codegen-interface ../core.codegen-interface)

for folder in plain twin; do
    echo 'mod a; fn main() -> u8 { a::value() }' > $folder/app.rt
    echo 'pub fn value() -> u8 { 1 }' > $folder/a.rt
done
echo 'pub fn value() -> u8 { 2 }' > twin/a.windows.rt

# mir FOLDER OUTPUT [OPTION...]. It runs in the folder, so that the files have the same names in each.
mir() {
    (cd "$1" && "$rattle" mir --crate-name app --library-crates core "${@:3}" "${below[@]}" --output "../$2" app.rt)
}

mir plain plain.linux
mir twin twin.linux
mir plain plain.windows --target x86_64-windows
mir twin twin.windows --target x86_64-windows
mir twin twin.explicit --target x86_64-linux

# The default target does not read a twin, so it gives what it gives with none.
cmp plain.linux twin.linux
cmp twin.linux twin.explicit
# With no twin, the Windows target reads the same files.
cmp plain.linux plain.windows
# With one, it reads the twin.
if cmp -s twin.linux twin.windows; then echo "the Windows target read the same files as Linux"; exit 1; fi

# Only a `rattle` that runs on Windows builds for Windows (tests/windows/build), so this one refuses the target, names
# the program that links for Windows, and leaves no file.
step build app --unproved "core=$core" app=twin/app.rt,core
chmod +x app.build
status=0
./app.build || status=$?
[[ $status == 1 ]]
rm app.build
for level in "" --baseline -O3 "--incremental"; do
    refuses 'link_windows' build --unproved --target x86_64-windows $level "core=$core" app=twin/app.rt,core
    [[ ! -e app.build ]]
done

# A step that makes or checks a proof refuses it, and says why.
for proof in contracts theorem; do
    refuses 'makes or checks a proof' $proof --target x86_64-windows twin/app.rt
done
for proof in typing verdict logic; do
    refuses 'makes or checks a proof' $proof --target x86_64-windows
done
# So does a step that reads no source.
refuses 'reads no source' export --target x86_64-windows plain.linux
# `object` takes it only with a back end that makes Windows code, and says so.
refuses 'only with `--baseline` or `-O3`' object --target x86_64-windows plain.linux
# The only other target is Linux.
refuses 'unknown target `x86_64-macos`' mir --target x86_64-macos twin/app.rt

# An interface or bodies say it if they were made for another target, or over one that was, and every step that reads one for a proof refuses it. Else a proof about
# Linux would have Windows's values. One for Linux says nothing of its target.
mkdir values && cd values
echo 'pub mod own; pub use own::VALUE; pub const fn value() -> u8 ensures { result ≡ 1 } { 1 }' > low.rt
echo 'pub const VALUE: u8 = 1;' > own.rt
echo 'pub const VALUE: u8 = 2;' | tee own.windows.rt own.arm64-macos.rt > own.aarch64-linux.rt
echo 'pub fn array() -> [u8; low::VALUE as usize] { [0; low::VALUE as usize] }' > middle.rt
echo 'fn main() -> u8 ensures { result ≡ 2 } { low::VALUE } #[cfg(test)] mod tests { #[test] fn holds() {} }' > app.rt

# interfaces NAME CRATE [OPTION...] writes NAME.rti, NAME.rtc and NAME.rtb, and NAME.alone.rtc by the step of its own.
interfaces() {
    "$rattle" interface --crate-name "$2" "${below[@]}" "${@:3}" --output "$1.rti" --codegen-output "$1.rtc" "$2.rt"
    "$rattle" codegen-interface --crate-name "$2" "${below[@]}" "${@:3}" --output "$1.alone.rtc" "$2.rt"
    "$rattle" bodies --crate-name "$2" --library-crates core "${below[@]}" "${@:3}" --output "$1.rtb" --export-output "$1.rtg" "$2.rt"
}

# says FILE LINE: the file's first line, without the compiler's hash.
says() {
    [[ $(LC_ALL=C head -n 1 "$1" | LC_ALL=C cut -d' ' -f3-) == "$2" ]] || { echo "$1 should say: $2"; head -n 1 "$1"; exit 1; }
}

# for_target NAME "TARGET [over TARGET]"
for_target() {
    says "$1.rti" "interface${2:+ for $2}"
    says "$1.rtc" "codegen-interface${2:+ for $2}"
    says "$1.alone.rtc" "codegen-interface${2:+ for $2}"
    says "$1.rtb" "bodies${2:+ for $2}"
    says "$1.rtg" "bodies${2:+ for $2}"
    "$rattle" export --crate-name "$1" --output again.rtg "$1.rtb"
    says again.rtg "bodies${2:+ for $2}"
}

over() { below=(--interface ../core.interface --codegen-interface ../core.codegen-interface "$@"); }
over
interfaces linux low
interfaces explicit low --target x86_64-linux
cmp linux.rti explicit.rti
cmp linux.rtc explicit.rtc
cmp linux.rtb explicit.rtb
for_target linux ""
over --interface linux.rti --codegen-interface linux.rtc
interfaces over_linux middle
for_target over_linux ""
# A pipe can be read once only.
for file in interface codegen-interface; do
    "$rattle" $file --crate-name low --library-crates core --interface <(cat ../core.interface) \
        --codegen-interface <(cat ../core.codegen-interface) --output piped.$file low.rt
done
cmp linux.rti piped.interface
cmp linux.alone.rtc piped.codegen-interface
# Neither a target that no compiler has nor one that says it is for Linux is known.
for word in x86_64-plan9 x86_64-linux; do
    { echo "$(LC_ALL=C head -n 1 linux.rti) for $word"; LC_ALL=C tail -n +2 linux.rti; } > "$word.rti"
    refuses "is the wrong kind of file: expected \`interface\`, found \`interface for $word\`" \
        mir --interface ../core.interface --interface "$word.rti" app.rt
done

# proof_refuses KIND FILE "TARGET [over TARGET]" ARGUMENT...: `theorem --tests` reads the interfaces before it needs any
# logic. `contracts`, and `theorem` without it, read them by the same function, but later.
proof_refuses() {
    refuses "error: $2 is the \`$1 for $3\`, and every proof is about \`x86_64-linux\`" theorem --tests "${@:4}" app.rt
}
core_=(--interface ../core.interface --codegen-interface ../core.codegen-interface)

for other in x86_64-windows arm64-macos aarch64-linux; do
    "$rattle" interface --target $other --crate-name core --library-crates core --output own_core.rti --codegen-output own_core.rtc "$core"
    says own_core.rti "interface for $other"
    below=(--interface own_core.rti --codegen-interface own_core.rtc)
    interfaces own low --target $other
    for_target own $other
    over
    interfaces other low --target $other
    for_target other "$other over x86_64-linux"
    # What is made over such an interface for Linux may have its values, so it says both, whichever of the two files tells.
    over --interface other.rti --codegen-interface other.rtc
    interfaces over_other middle
    for_target over_other "x86_64-linux over $other"
    over --interface linux.rti --codegen-interface other.rtc
    interfaces over_layouts middle
    for_target over_layouts "x86_64-linux over $other"
    proof_refuses interface own.rti $other "${core_[@]}" --interface own.rti --codegen-interface linux.rtc
    proof_refuses interface other.rti "$other over x86_64-linux" "${core_[@]}" --interface other.rti --codegen-interface linux.rtc
    proof_refuses codegen-interface other.rtc "$other over x86_64-linux" "${core_[@]}" --interface linux.rti --codegen-interface other.rtc
    proof_refuses interface over_other.rti "x86_64-linux over $other" "${core_[@]}" --interface linux.rti --codegen-interface linux.rtc \
        --interface over_other.rti --codegen-interface over_other.rtc
    proof_refuses interface other.rti "$other over x86_64-linux" --if-io-tests other.rti
    # A step that leads to no proof takes them, as ever: this one is for x86-64 Linux.
    step object app --baseline "${core_[@]}" --interface other.rti --codegen-interface other.rtc app.rt
done

# An ARM64 `build` takes only what was made for its target, with all below it, and no other `build` takes what was made for an
# ARM64 one: the numbers of another `std` aren't those that the program's `cfg` picks.
# built TARGET: `core`, `used`, and `unused`, which no program here needs.
built() {
    mkdir -p "built/$1"
    built_crate "$1/core" "$1" "$core"
    built_crate "$1/unused" "$1" low.rt $(over_core "$1")
    built_crate "$1/used" "$1" low.rt $(over_core "$1")
}
over_core() { echo --interface "built/$1/core.rti" --codegen-interface "built/$1/core.rtc"; }
# built_crate NAME TARGET SOURCE [OPTION...]
built_crate() {
    local options=(--target "$2" --crate-name "${1##*/}" --library-crates core "${@:4}")
    "$rattle" interface "${options[@]}" --codegen-output "built/$1.rtc" --output "built/$1.rti" "$3"
    "$rattle" bodies "${options[@]}" --output "built/$1.rtb" "$3"
}
# build_refuses PATH KIND "TARGET[ over TARGET]" CRATE...
build_refuses() {
    local what="for \`${3%% *}\`, and" again="make this crate's files again"
    [[ $3 != *over* ]] || what="for \`${3%% *}\` over a crate for \`${3##* }\`, and" again="make the files of this crate and of those below it again"
    for level in "${levels[@]}"; do
        refuses "error: built/$1 is the \`$2\` $what this build is for \`$own\`; $again with \`--target $own\`" \
            build --unproved --target $own $level "${@:4}" < /dev/null
        [[ ! -e app.build ]] || { echo "build left a program from built/$1"; exit 1; }
    done
}
echo 'pub fn value() -> u8 { 1 }' > low.rt
echo 'fn main() -> u8 { 0 }' > uses.rt
echo 'fn main() -> u8 { used::value() }' > uses_used.rt
all=(x86_64-linux x86_64-windows arm64-macos aarch64-linux)
for made in "${all[@]}"; do built $made; done
# For Windows only a `rattle` that runs there builds. Any other one refuses the target, whatever the crates were made for.
for made in arm64-macos aarch64-linux; do
    refuses 'link_windows' build --unproved --target x86_64-windows -O3 core=built/$made/core.rti app=uses.rt,core
    [[ ! -e app.build ]] || { echo "build left a program for Windows over $made"; exit 1; }
done
for own in x86_64-linux arm64-macos aarch64-linux; do
    # For x86-64 only `-O3` reads the bodies, and every level the interfaces.
    if [[ $own == x86_64-linux ]]; then
        levels=("" --baseline --incremental)
        for made in arm64-macos aarch64-linux; do
            build_refuses $made/core.rti interface $made core=built/$made/core.rti app=uses.rt,core
        done
    fi
    levels=(-O3)
    [[ $own == x86_64-linux ]] || levels+=("" --incremental)
    mkdir -p built/mixed
    core_=core=built/$own/core.rti
    app=(app=uses_used.rt,core,used)
    step build app --unproved -O3 --target $own $core_ unused=built/$own/unused.rti,core used=built/$own/used.rti,core "${app[@]}"
    [[ -s app.build ]] || { echo "no program for $own"; exit 1; }
    rm app.build
    for made in "${all[@]}"; do
        [[ $made != "$own" ]] || continue
        # Between these two `build` takes a mix.
        [[ $own/$made != x86_64-linux/x86_64-windows ]] || continue
        build_refuses $made/core.rti interface $made core=built/$made/core.rti app=uses.rt,core
        # Of a crate that the source doesn't need, `build` reads only the bodies.
        build_refuses $made/unused.rtb bodies $made $core_ unused=built/$made/unused.rti,core app=uses.rt,core
        # Each of the three files tells it, so none is left from before.
        for file in rtc:codegen-interface rtb:bodies; do
            cp built/$own/used.* built/mixed
            cp built/$made/used.${file%:*} built/mixed
            build_refuses mixed/used.${file%:*} ${file#*:} $made $core_ used=built/mixed/used.rti,core "${app[@]}"
        done
        # A crate that was made for another target, over the right ones, and the other way round.
        built_crate mixed/used $made low.rt $(over_core $own)
        build_refuses mixed/used.rti interface "$made over $own" $core_ used=built/mixed/used.rti,core "${app[@]}"
        built_crate mixed/used $own low.rt $(over_core $made)
        build_refuses mixed/used.rti interface "$own over $made" $core_ used=built/mixed/used.rti,core "${app[@]}"
    done
done

# A crate's interfaces can be the same for two targets when its code isn't. Then only the header of its bodies tells: `.rtb` for `-O3`
# and an ARM64 `build`, and `.rtg` for the other two levels of x86-64 Linux, which copy generic code from it. `object` makes
# x86-64 code, and an object says no target, so it takes no bodies for an ARM64 one. Nor does it take exports of them.
mkdir -p same/{alike,differ}
cat > same/low.rt << 'END'
mod own;
pub fn generic<T: Copy>(it: T) -> u8 { own::generic(it) }
pub fn plain() -> u8 { own::plain() }
END
for file in own own.windows own.arm64-macos own.aarch64-linux; do
    value=2
    [[ $file != own ]] || value=1
    echo "pub fn generic<T: Copy>(_: T) -> u8 { 1 } pub fn plain() -> u8 { $value }" > same/alike/$file.rt
    echo "pub fn generic<T: Copy>(_: T) -> u8 { $value } pub fn plain() -> u8 { 1 }" > same/differ/$file.rt
done
echo 'fn main() -> u8 { low::generic(0u8).wrapping_add(low::plain()) }' > same/app.rt
linux=built/x86_64-linux
linux_core=(--interface built/x86_64-linux/core.rti --codegen-interface built/x86_64-linux/core.rtc)
"$rattle" export --crate-name core --output built/x86_64-linux/core.rtg built/x86_64-linux/core.rtb
"$rattle" object --crate-name core --library-crates core --output built/x86_64-linux/core.rts built/x86_64-linux/core.rtb
for kind in alike differ; do
    cp same/low.rt same/$kind
    for made in "${all[@]}"; do
        folder=$kind/$made
        mkdir -p built/$folder
        below=("${linux_core[@]}")
        [[ $made != a* ]] || read -ra below <<< "$(over_core $made)"
        built_crate $folder/low $made same/$kind/low.rt "${below[@]}"
        "$rattle" export --crate-name low --output built/$folder/low.rtg built/$folder/low.rtb
        # Past the first line, both interfaces are the same.
        for file in rti rtc; do
            cmp <(LC_ALL=C tail -n +2 built/$folder/low.$file) <(LC_ALL=C tail -n +2 built/$kind/x86_64-linux/low.$file)
        done
        if [[ $made == a* ]]; then
            for level in "" -O3 "-O3 --whole-program"; do
                refuses "error: built/$folder/low.rtb is the \`bodies\` for \`$made\`, and \`object\` makes x86-64 code" \
                    object $level built/$folder/low.rtb $linux/core.rtb
            done
            refuses "error: built/$folder/low.rtg is the \`bodies\` for \`$made\`, and \`object\` makes x86-64 code" \
                object $linux/core.rtb built/$folder/low.rtg
            for level in -O3 "-O3 --whole-program"; do
                refuses "error: built/$folder/low.rtb is the \`bodies\` for \`$made\`, and \`object\` makes x86-64 code" \
                    object $level $linux/core.rtb built/$folder/low.rtb
            done
        else
            "$rattle" object --crate-name low --library-crates core --output built/$folder/low.rts built/$folder/low.rtb $linux/core.rtg
        fi
    done
    own=x86_64-linux
    for made in "${all[@]}"; do
        # mixed_low FILE...: Linux's files, and in the place of these the target's.
        mixed_low() {
            local file
            cp built/$kind/$own/low.* built/mixed
            for file in "$@"; do cp built/$kind/$made/low.$file built/mixed; done
        }
        low=(core=built/$own/core.rti low=built/mixed/low.rti,core app=same/app.rt,core,low)
        if [[ $made == a* ]]; then
            levels=("" --incremental)
            mixed_low rtg
            build_refuses mixed/low.rtg bodies $made "${low[@]}"
            # Of a crate that no source lists, `build` reads no interface, but the export.
            mixed_low rti rtc rtg rtb
            build_refuses mixed/low.rtg bodies $made core=built/$own/core.rti low=built/mixed/low.rti,core app=uses.rt,core
            levels=(-O3)
            mixed_low rtb
            build_refuses mixed/low.rtb bodies $made "${low[@]}"
        else
            # Between Linux and Windows `build` takes a mix, as before.
            for level in "" --incremental -O3; do
                mixed_low rts rtg rtb
                step build app --unproved $level "${low[@]}" < /dev/null
                [[ -s app.build ]] || { echo "no program over $made at '$level'"; exit 1; }
                rm app.build
            done
        fi
    done
    # An ARM64 `build` reads `.rtb` at each level, and never an export.
    for own in arm64-macos aarch64-linux; do
        levels=("" --incremental -O3)
        for made in "${all[@]}"; do
            [[ $made != "$own" ]] || continue
            mixed_low rtb
            what=$made
            [[ $made != x86_64-windows ]] || what="$made over x86_64-linux"
            build_refuses mixed/low.rtb bodies "$what" "${low[@]/x86_64-linux/$own}"
            mixed_low rtg
            step build app --unproved --target $own "${low[@]/x86_64-linux/$own}"
            [[ -s app.build ]] || { echo "no program for $own beside an export for $made"; exit 1; }
            rm app.build
        done
    done
done

# An interface names one other target. Of several it is an ARM64 one, else a crate for Windows between would hide it from `build`, and the
# program would have its values. chained_crate NAME TARGET SOURCE [DEPENDENCY...] makes one of the chain.
chained_crate() {
    local dependency made_from=("$2" "$3")
    for dependency in "${@:4}"; do
        made_from+=(--interface "built/chain/$dependency.rti" --codegen-interface "built/chain/$dependency.rtc")
    done
    built_crate "chain/$1" "${made_from[@]}"
    # `object` and `build` take none of these, so another crate's are there. Only the interface should stop the `build`.
    cp $linux/core.rts "built/chain/$1.rts"
    cp $linux/core.rtg "built/chain/$1.rtg"
}
mkdir built/chain
echo 'pub mod own; pub const VALUE: u8 = own::VALUE;' > lowest.rt
echo 'pub const VALUE: u8 = lowest::VALUE;' > between.rt
echo 'pub const VALUE: u8 = between::VALUE;' > highest.rt
echo 'fn main() -> u8 { highest::VALUE }' > uses_highest.rt
own=x86_64-linux
levels=("" --incremental)
chained_crate linux x86_64-linux low.rt
for made in arm64-macos aarch64-linux; do
    chained_crate lowest $made lowest.rt
    # For Windows too, over one for Linux first, as `core` often is. Only a `rattle` on Windows has a `build` that reads this.
    chained_crate between x86_64-windows between.rt linux lowest
    says built/chain/between.rti "interface for x86_64-windows over $made"
    refuses "error: built/chain/between.rtb is the \`bodies\` for \`x86_64-windows\` over a crate for \`$made\`, and \`object\` makes x86-64 code" \
        object -O3 --target x86_64-windows built/chain/between.rtb
    # The other order: a later one for Linux doesn't take its place.
    chained_crate between x86_64-windows between.rt lowest linux
    says built/chain/between.rti "interface for x86_64-windows over $made"
    chained_crate between x86_64-windows between.rt lowest
    chained_crate highest x86_64-linux highest.rt between
    build_refuses chain/highest.rti interface "x86_64-linux over $made" lowest=built/chain/lowest.rti between=built/chain/between.rti,lowest \
        highest=built/chain/highest.rti,between app=uses_highest.rt,highest
done
