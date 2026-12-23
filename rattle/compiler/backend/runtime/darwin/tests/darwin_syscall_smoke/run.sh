#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Standalone runner for the Darwin syscall smoke test.
#
# Compiles main.rt via Build.sh, executes the resulting binary, and verifies
# that every syscall test prints "PASS:" and the exit code is 0.
#
# Usage:
#   ./run.sh [--work <dir>]
#
# Environment:
#   RATTLE_ROOT   Override the detected repository root.
#   BUILD_SH      Override the path to Build.sh.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RATTLE_ROOT="${RATTLE_ROOT:-$(cd "$SCRIPT_DIR/../../../../../.." && pwd)}"
BUILD_SH="${BUILD_SH:-$RATTLE_ROOT/macos-arm64/Build.sh}"
WORK="${TMPDIR:-/tmp}/darwin_syscall_smoke"

while [ $# -gt 0 ]; do
    case "$1" in
        --work) WORK="$2"; shift 2 ;;
        *)      echo "error: unknown option $1" >&2; exit 1 ;;
    esac
done

SOURCE="$SCRIPT_DIR/main.rt"
NAME="syscall_smoke"

echo ""
echo "Darwin syscall smoke test"
echo "  source: $SOURCE"
echo "  build:  $BUILD_SH"
echo "  work:   $WORK"
echo ""

# --- Prerequisites ---
if [ ! -f "$SOURCE" ]; then
    echo "FAIL: source not found: $SOURCE" >&2
    exit 1
fi

if [ ! -f "$BUILD_SH" ]; then
    echo "SKIP: Build.sh not found at $BUILD_SH" >&2
    echo "  Set BUILD_SH= or ensure bootstrap has been run." >&2
    exit 2
fi

mkdir -p "$WORK"

# --- Build ---
echo "  Compiling $NAME ..."
if ! bash "$BUILD_SH" "$SOURCE" --name "$NAME" --output "$WORK" > "$WORK/build.log" 2>&1; then
    echo "FAIL: build failed" >&2
    echo "--- build.log ---" >&2
    cat "$WORK/build.log" >&2
    exit 1
fi

if [ ! -x "$WORK/$NAME" ]; then
    echo "FAIL: binary not produced at $WORK/$NAME" >&2
    exit 1
fi

SIZE=$(stat -f%z "$WORK/$NAME")
echo "  Binary: $WORK/$NAME (${SIZE} bytes)"

# --- Execute ---
echo "  Running $NAME ..."
set +e
"$WORK/$NAME" > "$WORK/stdout.log" 2>"$WORK/stderr.log"
EXIT_CODE=$?
set -e

echo ""
cat "$WORK/stdout.log"

# --- Verify ---
EXPECTED_TESTS=(
    write
    getpid
    getuid
    getcwd
    clock_gettime
    open_read_close
    socket_close
    pipe
    getpgrp
    umask
)
MISSING=0

for t in "${EXPECTED_TESTS[@]}"; do
    if ! grep -q "^PASS: $t\$" "$WORK/stdout.log"; then
        echo "MISSING: PASS: $t" >&2
        MISSING=$((MISSING + 1))
    fi
done

FAIL_COUNT=$(grep -c "^FAIL:" "$WORK/stdout.log" 2>/dev/null || true)

echo ""
if [ "$EXIT_CODE" -ne 0 ]; then
    echo "FAIL: exit code $EXIT_CODE (expected 0)" >&2
    exit 1
elif [ "$MISSING" -ne 0 ]; then
    echo "FAIL: $MISSING expected PASS lines missing from output" >&2
    exit 1
elif [ "${FAIL_COUNT:-0}" -ne 0 ]; then
    echo "FAIL: $FAIL_COUNT tests reported FAIL" >&2
    exit 1
else
    echo "OK: All ${#EXPECTED_TESTS[@]} syscall tests passed (exit 0)"
    exit 0
fi
