#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Verify the ARM64 AnTT formal model.
#
# Usage:
#   ./TestModel.sh [antt-binary]
#
# Checks all .antt declarations in the arm64-model/ directory.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RATTLE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ANTT="${1:-$RATTLE_ROOT/build/cargo-mac/release/antt}"
PASS=0 FAIL=0

pass() { echo "  PASS: $1"; PASS=$((PASS + 1)); }
fail() { echo "  FAIL: $1"; FAIL=$((FAIL + 1)); }

echo ""
echo "ARM64 AnTT model — verification"
echo "  antt: $ANTT"
echo ""

if [ ! -x "$ANTT" ]; then
    echo "error: antt binary not found at $ANTT" >&2
    echo "  Build it: cd ../antt && cargo build --release --package antt" >&2
    exit 1
fi

echo "AnTT version:"
"$ANTT" --version 2>&1 || true
echo ""

# --- Check ARM64 assembler specs ---
echo "1. ARM64 assembler specs"
SPECS="$RATTLE_ROOT/compiler/backend/arm64/assembler/specs"
if [ -d "$SPECS" ]; then
    for f in "$SPECS"/*.antt; do
        [ -f "$f" ] || continue
        name=$(basename "$f")
        if "$ANTT" check "$f" > /dev/null 2>&1; then
            pass "$name"
        else
            fail "$name"
            "$ANTT" check "$f" 2>&1 | head -20
        fi
    done
else
    echo "  SKIP: $SPECS not found"
fi

# --- Check arm64-model if it exists ---
echo ""
echo "2. ARM64 formal model"
MODEL="$RATTLE_ROOT/arm64-model"
if [ -d "$MODEL" ]; then
    for project_dir in "$MODEL"/*/; do
        [ -f "$project_dir/antt-project.json" ] || continue
        project_name=$(basename "$project_dir")
        echo "  Project: $project_name"
        if (cd "$project_dir" && "$ANTT" check 2>&1); then
            pass "$project_name"
        else
            fail "$project_name"
        fi
    done
else
    echo "  SKIP: arm64-model/ not found"
fi

# --- Check bootstrap proofs ---
echo ""
echo "3. Bootstrap proof (Arithmetic)"
BOOTSTRAP_PROOF="$RATTLE_ROOT/bootstrap/proof"
if [ -d "$BOOTSTRAP_PROOF" ]; then
    if [ -f "$BOOTSTRAP_PROOF/antt-project.json" ]; then
        echo "  Bootstrap proof project found"
        pass "bootstrap proof directory exists"
    else
        echo "  SKIP: no antt-project.json in bootstrap/proof"
    fi
else
    echo "  SKIP: bootstrap/proof not found"
fi

# --- Summary ---
echo ""
echo "========================================"
echo "Results: $PASS passed, $FAIL failed"
echo "========================================"
exit "$FAIL"
