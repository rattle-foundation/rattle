#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that `rattle build` notes each `.rs` crate that names no edition, since some temporaries end at another time
# before 2024, and that it notes no other crate. It runs the programs, so it needs a sandbox.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/core")
mkdir -p "$1"
cd "$1"

# `main` gives 0 if the temporary of a block's last expression ends before the block's variable, as in 2024, and else 1.
cat > app.rs << 'END'
use core::cell::Cell;

struct Notes<'a>(&'a Cell<u8>, u8);

impl Notes<'_> {
    fn number(&self) -> u8 {
        self.1
    }
}

impl Drop for Notes<'_> {
    fn drop(&mut self) {
        self.0.set(self.0.get() * 4 + self.1);
    }
}

fn block(order: &Cell<u8>) -> u8 {
    let _variable = Notes(order, 1);
    Notes(order, 2).number()
}

fn main() -> u8 {
    let order = Cell::new(0);
    block(&order);
    if order.get() == 2 * 4 + 1 { 0 } else { 1 }
}
END

sed 's/^fn main() -> u8/pub fn run() -> u8/' app.rs > low.rs
echo 'fn main() -> u8 { low::run() }' > plain.rt

# build STATUS OPTIONS CRATE...: the program gives that status. Its notes go to `notes`.
build() {
    expected=$1
    read -ra options <<< "$2"
    shift 2
    "$rattle" build --unproved --crate-name app --library-crates core --output app "${options[@]}" "core=$core.rti" "$@" 2> notes \
        || { cat notes; exit 1; }
    ./app && status=0 || status=$?
    [[ $status == "$expected" ]] || { echo "$*: $status, and not $expected"; exit 1; }
}

# notes CRATE...: these crates are noted, and no others.
notes() {
    found=$(sed -n 's/^note: `\(.*\)` gets the rules of Rust 2024; .*/\1/p' notes | tr '\n' ' ')
    [[ $found == "${*:+$* }" ]] || { echo "noted '$found', and not '$*'"; cat notes; exit 1; }
}

build 0 '' app=app.rs,core
notes app
build 1 '--edition app/2021' app=app.rs,core
notes
build 0 '--edition app/2024' app=app.rs,core
notes
build 0 '' low=low.rs,core app=plain.rt,core,low
notes low
