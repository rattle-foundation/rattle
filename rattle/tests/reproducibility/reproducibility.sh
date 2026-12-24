#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Check thread count and fixture source path separately with fresh builds.
set -euo pipefail

here=$(dirname "$(realpath -s "$0")")
rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "${RATTLE_CORE:-$here/../../library/core/src/lib.rt}")
mkdir -p "$1"
work=$(mktemp -d "$(realpath "$1")/reproducibility.XXXXXX")
for folder in short "longer work tree"; do
    run="$work/$folder"
    mkdir -p "$run/source" "$run/results"
    cp "$here"/fixture/*.rt "$run/source/"
    # Hold the absolute source and output paths fixed when changing only threads.
    for threads in 1 32; do
        (
            cd "$run/source"
            test ! -e program
            "$rattle" build --unproved --library-crates core --threads "$threads" --crate-name app --output program \
                "core=$core" low=low.rt,core high=high.rt,core app=app.rt,core,low,high
            test -s program
            mv program "$run/results/$threads"
        )
    done
done

# A failing comparison prints the differing paths and first byte, even under CI.
reference="$work/short/results/1"
for variant in "short/results/32" "longer work tree/results/1" "longer work tree/results/32"; do
    cmp "$reference" "$work/$variant"
done
"$reference"
