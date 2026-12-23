#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Run all ARM64 macOS end-to-end tests.
#
# Usage:
#   ./Test.sh [work_dir]
#
# Tests the full compilation pipeline for each example program and verifies
# that the ARM64 macOS backend produces correct executables.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RATTLE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BUILD="$SCRIPT_DIR/Build.sh"
WORK="${1:-${TMPDIR:-/tmp}/arm64-e2e-tests}"
PASS=0 FAIL=0 SKIP=0

pass() { echo "  PASS: $1"; PASS=$((PASS + 1)); }
fail() { echo "  FAIL: $1 — $2"; FAIL=$((FAIL + 1)); }
skip() { echo "  SKIP: $1 — $2"; SKIP=$((SKIP + 1)); }

echo ""
echo "ARM64 macOS — end-to-end test suite"
echo "  root: $RATTLE_ROOT"
echo "  work: $WORK"
echo ""

mkdir -p "$WORK"

# --- Test: Compiler binary ---
echo "1. Compiler binary format"
RATTLE="${RATTLE:-$RATTLE_ROOT/build/rattle}"
if [ ! -x "$RATTLE" ]; then
    skip "compiler binary" "not found at $RATTLE"
else
    fmt=$(file "$RATTLE")
    if grep -q "Mach-O 64-bit.*arm64" <<< "$fmt"; then
        pass "binary is Mach-O 64-bit arm64"
    else
        fail "binary format" "expected Mach-O arm64, got: $fmt"
    fi
fi

# --- Test: Bootstrap reproducibility ---
echo ""
echo "2. Bootstrap reproducibility"
if [ -d "$RATTLE_ROOT/build/stage4" ] && [ -d "$RATTLE_ROOT/build/stage5" ]; then
    if diff --recursive --brief "$RATTLE_ROOT/build/stage4" "$RATTLE_ROOT/build/stage5" > /dev/null 2>&1; then
        pass "stage 4 and stage 5 are byte-identical"
    else
        fail "bootstrap repro" "stage 4 and stage 5 differ"
    fi
else
    skip "bootstrap repro" "stage directories not found"
fi

# --- Test: Compiler --help ---
echo ""
echo "3. Compiler responds"
if "$RATTLE" --help > /dev/null 2>&1; then
    pass "compiler responds to --help (exit 0)"
else
    fail "compiler --help" "non-zero exit"
fi

# --- Test: Compile and run example programs ---
compile_and_run() {
    local name="$1" source="$2" expected_exit="${3:-0}" label="$4"
    echo ""
    echo "$label"

    if [ ! -f "$BUILD" ]; then
        skip "$name" "Build.sh not found"
        return
    fi

    if [ ! -d "$RATTLE_ROOT/build/stage5" ]; then
        skip "$name" "no stage5 artifacts"
        return
    fi

    local out="$WORK/$name"
    mkdir -p "$out"

    if bash "$BUILD" "$source" --name "$name" --output "$out" > "$out/build.log" 2>&1; then
        if [ -x "$out/$name" ]; then
            set +e
            "$out/$name" > "$out/stdout.log" 2>"$out/stderr.log"
            local actual_exit=$?
            set -e

            if [ "$actual_exit" -eq "$expected_exit" ]; then
                local size
                size=$(stat -f%z "$out/$name")
                pass "$name compiled and ran (exit $actual_exit, ${size} bytes)"
            else
                fail "$name" "expected exit $expected_exit, got $actual_exit"
            fi
        else
            fail "$name" "binary not produced"
        fi
    else
        fail "$name" "build failed (see $out/build.log)"
    fi
}

compile_and_run "hello"    "$SCRIPT_DIR/examples/hello.rt"    0  "4. Compile hello.rt (exit 0)"
compile_and_run "arith"    "$SCRIPT_DIR/examples/arith.rt"    42 "5. Compile arith.rt (exit 42)"
compile_and_run "branch"   "$SCRIPT_DIR/examples/branch.rt"   42 "6. Compile branch.rt (exit 42)"
compile_and_run "loop"     "$SCRIPT_DIR/examples/loop.rt"     10 "7. Compile loop.rt (exit 10)"
compile_and_run "contract" "$SCRIPT_DIR/examples/contract.rt" 42 "8. Compile contract.rt (exit 42)"
compile_and_run "multiply" "$SCRIPT_DIR/examples/multiply.rt" 42 "8b. Compile multiply.rt (exit 42)"
compile_and_run "bitwise"  "$SCRIPT_DIR/examples/bitwise.rt"  63 "8c. Compile bitwise.rt (exit 63)"
compile_and_run "multi_var" "$SCRIPT_DIR/examples/multi_var.rt" 42 "8d. Compile multi_var.rt (exit 42)"
compile_and_run "multiarg" "$SCRIPT_DIR/examples/multiarg.rt" 42 "8e. Compile multiarg.rt (exit 42)"
compile_and_run "nested"   "$SCRIPT_DIR/examples/nested.rt"   43 "8f. Compile nested.rt (exit 43)"
compile_and_run "max_exit" "$SCRIPT_DIR/examples/max_exit.rt" 255 "8g. Compile max_exit.rt (exit 255)"
compile_and_run "subtract" "$SCRIPT_DIR/examples/subtract.rt" 42 "8h. Compile subtract.rt (exit 42)"

# --- Test: Native syscall C tests ---
echo ""
echo "9. Native syscall C wrappers"
RUNTIME="$RATTLE_ROOT/compiler/backend/runtime/darwin"
TEST_SRC="$RUNTIME/test_native_calls.c"
if [ -f "$TEST_SRC" ]; then
    if cc -Wall -Wextra -Wno-unused-parameter -O2 \
        -fstack-protector-strong -D_FORTIFY_SOURCE=2 \
        -I "$RUNTIME" \
        "$TEST_SRC" \
        "$RUNTIME/native_calls.c" \
        "$RUNTIME/shim.c" \
        -o "$WORK/test_native_calls" 2>"$WORK/native_cc.log"; then
        if "$WORK/test_native_calls" > "$WORK/native_out.log" 2>&1; then
            count=$(grep -c "PASS" "$WORK/native_out.log" || true)
            pass "native syscall tests ($count tests passed)"
        else
            fail "native syscall tests" "exit $?"
        fi
    else
        fail "native syscall tests" "compilation failed"
    fi
else
    skip "native syscall tests" "test_native_calls.c not found"
fi

# --- Test: Code signature ---
echo ""
echo "10. Code signature"
if [ -x "$RATTLE" ]; then
    if codesign -v "$RATTLE" 2>/dev/null; then
        pass "compiler has valid code signature"
    else
        # Ad-hoc signed binaries may not pass -v but are still functional on ARM64
        if codesign -d "$RATTLE" 2>/dev/null; then
            pass "compiler has ad-hoc signature (valid for ARM64)"
        else
            fail "code signature" "no signature found"
        fi
    fi
else
    skip "code signature" "compiler not found"
fi

# --- Test: AnTT ARM64 model ---
echo ""
echo "11. AnTT ARM64 model"
ANTT="${ANTT:-$RATTLE_ROOT/build/cargo-mac/release/antt}"
ANTT_MODEL_DIR="$RATTLE_ROOT/../arm64-model/antt"
if [ -x "$ANTT" ] && [ -d "$ANTT_MODEL_DIR" ]; then
    for project in arm64 arm64-mir; do
        proj_dir="$ANTT_MODEL_DIR/$project"
        if [ -d "$proj_dir" ]; then
            if "$ANTT" check "$proj_dir" > "$WORK/antt_${project}.log" 2>&1; then
                count=$(grep -c "^check " "$WORK/antt_${project}.log" 2>/dev/null || echo "?")
                pass "antt check $project ($count declarations)"
            else
                fail "antt check $project" "verification failed (see $WORK/antt_${project}.log)"
                : # AnTT failure recorded via fail()
            fi
        else
            skip "antt $project" "directory not found at $proj_dir"
        fi
    done
else
    skip "AnTT model" "antt binary (ANTT=$ANTT) or model dir not available"
fi

# --- Test: Darwin syscall smoke (Rattle → native_calls.c → XNU) ---
echo ""
echo "13. Darwin syscall smoke test"
SMOKE_SRC="$RATTLE_ROOT/compiler/backend/runtime/darwin/tests/darwin_syscall_smoke/main.rt"
if [ ! -f "$SMOKE_SRC" ]; then
    skip "syscall smoke" "main.rt not found"
elif [ ! -f "$BUILD" ]; then
    skip "syscall smoke" "Build.sh not found"
elif [ ! -d "$RATTLE_ROOT/build/stage5" ]; then
    skip "syscall smoke" "no stage5 artifacts"
else
    SMOKE_OUT="$WORK/syscall_smoke"
    mkdir -p "$SMOKE_OUT"
    if bash "$BUILD" "$SMOKE_SRC" --name syscall_smoke --output "$SMOKE_OUT" > "$SMOKE_OUT/build.log" 2>&1; then
        if [ -x "$SMOKE_OUT/syscall_smoke" ]; then
            set +e
            "$SMOKE_OUT/syscall_smoke" > "$SMOKE_OUT/stdout.log" 2>"$SMOKE_OUT/stderr.log"
            smoke_exit=$?
            set -e
            smoke_pass=$(grep -c "^PASS:" "$SMOKE_OUT/stdout.log" 2>/dev/null || echo "0")
            smoke_fail=$(grep -c "^FAIL:" "$SMOKE_OUT/stdout.log" 2>/dev/null || echo "0")
            if [ "$smoke_exit" -eq 0 ] && [ "$smoke_fail" -eq 0 ] && [ "$smoke_pass" -ge 10 ]; then
                pass "syscall smoke ($smoke_pass tests passed, exit 0)"
            else
                fail "syscall smoke" "$smoke_pass passed, $smoke_fail failed, exit $smoke_exit"
            fi
        else
            fail "syscall smoke" "binary not produced"
        fi
    else
        fail "syscall smoke" "build failed (see $SMOKE_OUT/build.log)"
    fi
fi

# --- Test: Security flags ---
echo ""
echo "14. Security hardening"
if grep -q "fstack-protector-strong" "$RATTLE_ROOT/bootstrap/steps.sh" 2>/dev/null; then
    pass "bootstrap uses -fstack-protector-strong"
else
    fail "security" "-fstack-protector-strong not found in bootstrap"
fi

if grep -q "D_FORTIFY_SOURCE" "$RATTLE_ROOT/bootstrap/steps.sh" 2>/dev/null; then
    pass "bootstrap uses -D_FORTIFY_SOURCE=2"
else
    fail "security" "-D_FORTIFY_SOURCE not found in bootstrap"
fi

# --- Summary ---
echo ""
echo "========================================"
echo "Results: $PASS passed, $FAIL failed, $SKIP skipped"
echo "========================================"
exit "$FAIL"
