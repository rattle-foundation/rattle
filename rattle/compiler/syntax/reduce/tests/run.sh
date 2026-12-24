#!/usr/bin/env bash
# run.sh REDUCE CHECK LONG EXPECTED: reduces a copy of LONG and compares the result with EXPECTED.
set -euo pipefail
cp "$3" "$TEST_TMPDIR/long.rt"
chmod u+w "$TEST_TMPDIR/long.rt"
"$1" "$2" "$TEST_TMPDIR/long.rt"
diff -u "$4" "$TEST_TMPDIR/long.reduced.rt"
