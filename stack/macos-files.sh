#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# macos-files.sh: on a Mac, builds and tests what reads and writes files by name: the crates foreign, ui,
# ui-pwa and bindgen of stack/, then antt's command line and its process calls. It needs rustc and cargo
# (antt/rust-toolchain.toml), Node.js and a C compiler, and writes only to build folders. It ends with 0
# only if everything built, every test passed and each test that only a Mac can run did run.
set -euo pipefail
[ "$(uname -s)" = Darwin ] || { echo "macos-files.sh: this is for macOS" >&2; exit 2; }
cd "$(dirname "$0")"

STACK_OUT=$(mktemp -d)
export STACK_OUT
./test.sh foreign ui ui-pwa bindgen

# ran BINARY NAME: that one test is there and passes
ran() {
  "$STACK_OUT/$1-tests" "$2" 2>&1 | grep -q '^test result: ok\. [1-9]' || { echo "macos-files.sh: $2 did not run and pass" >&2; exit 1; }
}
ran ui a_link_put_in_place_after_the_check_is_seen_at_the_open
ran ui the_source_that_was_opened_is_the_one_that_is_judged
ran ui a_new_file_is_made_in_the_folder_that_was_judged
ran ui_pwa a_link_that_leads_out_of_the_site_is_refused
ran ui_pwa a_file_of_the_site_is_judged_by_what_was_opened

cd ../antt
log=$STACK_OUT/antt.log
cargo test -p antt-cli -p antt-process-sys 2>&1 | tee "$log"
grep -q 'keeps_the_access_list_of_the_file_on_macos \.\.\. ok' "$log" || { echo "macos-files.sh: the access list test did not run and pass" >&2; exit 1; }
echo "macos-files.sh: all passed"
