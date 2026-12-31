#!/bin/bash
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that `docs/REQUIRES.md` lists each safe function that the library exports with a `requires`, and no
# other: a build without proofs checks no such condition, so each one has to be looked at once. Add a new one to the
# list's class for what breaking it can do, and take a gone one out.
set -euo pipefail
export LC_ALL=C

rattle=$(realpath -s "$RATTLE")
library=$(realpath -s "$(dirname "$0")/../../library")
requires=$(realpath -s "$(dirname "$0")/../../docs/REQUIRES.md")
mkdir -p "$1/requires_list/below"
cd "$1/requires_list"

crates=(core global os access heap alloc std)
list=$(IFS=,; echo "${crates[*]}")
declare -A below=([core]="" [global]="core" [os]="core" [access]="core os" [heap]="core access os" [alloc]="core global" \
    [std]="core access alloc global heap os")
for crate in "${crates[@]}"; do
    options=()
    for dependency in ${below[$crate]}; do
        options+=(--interface "below/$dependency.interface" --codegen-interface "below/$dependency.codegen-interface")
    done
    for step in interface codegen-interface; do
        "$rattle" $step --library-crates "$list" --crate-name "$crate" --output "below/$crate.$step" "${options[@]}" \
            "$library/$crate/src/lib.rt"
    done
    "$rattle" contract-list --library-crates "$list" --crate-name "$crate" --output "$crate.jsonl" "${options[@]}" \
        "$library/$crate/src/lib.rt"
done

# Each function is one line, and its path comes right after its name.
cat ./*.jsonl | grep '"reason":"function"' | grep '"exported":true' | grep '"test_only":false' |
    grep '"unsafe":false' | grep '"kind":"requires"' |
    sed 's/^{"reason":"function","version":[0-9]*,"name":"[^"]*","path":"\([^"]*\)".*/\1/' | sort -u > found

# compare LIST: what differs between the list and the library, one line each.
compare() {
    sed -n 's/^- `\([^`]*\)`$/\1/p' "$1" | sort > listed
    uniq -d listed | sed 's/^/listed twice: /'
    comm -13 <(sort -u listed) found | sed 's/^/not listed: /'
    comm -23 <(sort -u listed) found | sed 's/^/listed, but the library has no such function: /'
}

compare "$requires" > differences
if [[ -s differences ]]; then
    echo "docs/REQUIRES.md differs from the library:"
    cat differences
    exit 1
fi

# The check itself: a list with a row too few, and one with a row too many, have to fail.
first=$(head -n 1 found)
grep -vxF -- "- \`$first\`" "$requires" > planted
[[ $(compare planted) == "not listed: $first" ]] || { echo "a missing row went unseen"; exit 1; }
{ cat "$requires"; echo '- `std::no_such_function`'; } > planted
[[ $(compare planted) == "listed, but the library has no such function: std::no_such_function" ]] ||
    { echo "a row for no function went unseen"; exit 1; }
