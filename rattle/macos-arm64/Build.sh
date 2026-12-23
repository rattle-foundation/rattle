#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Build a Rattle program to a native ARM64 macOS executable.
#
# Usage:
#   ./Build.sh <source.rt> [--name <name>] [--run] [--output <dir>]
#
# The build follows the same 4-stage pipeline as bootstrap/steps.sh:
#   1. interface  — type-check and produce .interface + .codegen-interface
#   2. object     — ARM64 baseline codegen to .object
#   3. link       — merge with stdlib objects to .link (Mach-O relocatable)
#   4. cc         — system linker joins with Darwin runtime to final executable
#
# Requires:
#   - build/rattle (the bootstrapped compiler)
#   - build/stage5/ (pre-compiled stdlib artifacts)
#   - compiler/backend/runtime/darwin/ (C runtime: entry.c, shim.c, threads.c, native_calls.c)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RATTLE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RATTLE="${RATTLE:-$RATTLE_ROOT/build/rattle}"
STAGE="${STAGE:-$RATTLE_ROOT/build/stage5}"
RUNTIME="$RATTLE_ROOT/compiler/backend/runtime/darwin"
IMAGE="$RATTLE_ROOT/build/cargo/aarch64-apple-darwin/release/image"

# --- Parse arguments ---
SOURCE=""
NAME=""
RUN=false
OUTPUT="${TMPDIR:-/tmp}/rattle-build"

while [ $# -gt 0 ]; do
    case "$1" in
        --name)   NAME="$2"; shift 2 ;;
        --run)    RUN=true; shift ;;
        --output) OUTPUT="$2"; shift 2 ;;
        -*)       echo "error: unknown option $1" >&2; exit 1 ;;
        *)        SOURCE="$1"; shift ;;
    esac
done

if [ -z "$SOURCE" ]; then
    echo "Usage: $0 <source.rt> [--name <name>] [--run] [--output <dir>]" >&2
    exit 1
fi

if [ ! -f "$SOURCE" ]; then
    echo "error: source file not found: $SOURCE" >&2
    exit 1
fi

if [ -z "$NAME" ]; then
    NAME="$(basename "$SOURCE" .rt)"
fi

# --- Verify prerequisites ---
if [ ! -x "$RATTLE" ]; then
    echo "error: compiler not found at $RATTLE" >&2
    echo "  Run the bootstrap first: ./bootstrap.sh" >&2
    exit 1
fi

if [ ! -d "$STAGE" ]; then
    echo "error: stage5 artifacts not found at $STAGE" >&2
    exit 1
fi

mkdir -p "$OUTPUT"

# --- Build dependency arguments (same as bootstrap/steps.sh source_step) ---
LIBRARY_CRATES="core,os,access,heap,global,alloc,std"
IFACE_ARGS=()
OBJECTS=()

# Exclude the compiler's own crate (rattle) — it has its own main/allocator.
for artifact in "$STAGE"/*.interface; do
    [ -f "$artifact" ] || continue
    crate_name="$(basename "$artifact" .interface)"
    case "$crate_name" in
        rattle) continue ;;
    esac
    IFACE_ARGS+=(--interface "$artifact")
    cgi="$STAGE/$crate_name.codegen-interface"
    [ -f "$cgi" ] && IFACE_ARGS+=(--codegen-interface "$cgi")
done

for artifact in "$STAGE"/*.object; do
    [ -f "$artifact" ] || continue
    case "$(basename "$artifact")" in
        rattle.object) continue ;;
    esac
    OBJECTS+=("$artifact")
done

COMMON_ARGS=(--library-crates "$LIBRARY_CRATES" --crate-name "$NAME" --target aarch64-macos)

# --- Stage 1: Interface (type checking) ---
echo "  [1/4] interface  $NAME"
"$RATTLE" interface "${COMMON_ARGS[@]}" \
    --output "$OUTPUT/$NAME.interface" \
    --codegen-output "$OUTPUT/$NAME.rtc" \
    "${IFACE_ARGS[@]}" \
    "$SOURCE" 2>"$OUTPUT/$NAME.interface.log" || {
    echo "FAIL: interface step failed" >&2
    cat "$OUTPUT/$NAME.interface.log" >&2
    exit 1
}
mv "$OUTPUT/$NAME.rtc" "$OUTPUT/$NAME.codegen-interface"

# --- Stage 2: Object (ARM64 baseline codegen) ---
echo "  [2/4] object     $NAME"
"$RATTLE" object "${COMMON_ARGS[@]}" \
    --baseline \
    --output "$OUTPUT/$NAME.object" \
    "${IFACE_ARGS[@]}" \
    "$SOURCE" 2>"$OUTPUT/$NAME.object.log" || {
    echo "FAIL: object step failed" >&2
    cat "$OUTPUT/$NAME.object.log" >&2
    exit 1
}

# --- Stage 3: Link (merge with stdlib) ---
echo "  [3/4] link       $NAME"
"$RATTLE" link "${COMMON_ARGS[@]}" \
    --unproved \
    --output "$OUTPUT/$NAME.link" \
    "${OBJECTS[@]}" "$OUTPUT/$NAME.object" 2>"$OUTPUT/$NAME.link.log" || {
    echo "FAIL: link step failed" >&2
    cat "$OUTPUT/$NAME.link.log" >&2
    exit 1
}

# --- Stage 4: System link (Mach-O executable) ---
echo "  [4/4] cc         $NAME"
CC_ARGS=(-O2 -flto -fPIE -fvisibility=hidden
    -fstack-protector-strong -D_FORTIFY_SOURCE=2
    -fno-common -ftrivial-auto-var-init=zero
    -mmacosx-version-min="${MACOSX_DEPLOYMENT_TARGET:-13.0}"
    -I "$RUNTIME"
    "$OUTPUT/$NAME.link"
    "$RUNTIME/entry.c" "$RUNTIME/shim.c" "$RUNTIME/threads.c" "$RUNTIME/native_calls.c")

# If the AnTT image exists (stages 2+), include it.
[ ! -e "$IMAGE" ] || CC_ARGS+=("$IMAGE" -lc++)

cc "${CC_ARGS[@]}" -o "$OUTPUT/$NAME" -lSystem 2>"$OUTPUT/$NAME.cc.log" || {
    echo "FAIL: system link failed" >&2
    cat "$OUTPUT/$NAME.cc.log" >&2
    exit 1
}

strip -x "$OUTPUT/$NAME"
chmod +x "$OUTPUT/$NAME"
SIZE=$(stat -f%z "$OUTPUT/$NAME")
echo "  OK: $OUTPUT/$NAME (${SIZE} bytes)"

# --- Optionally run ---
if $RUN; then
    echo ""
    echo "  Running $OUTPUT/$NAME ..."
    "$OUTPUT/$NAME"
    EXIT_CODE=$?
    echo "  Exit code: $EXIT_CODE"
    exit $EXIT_CODE
fi
