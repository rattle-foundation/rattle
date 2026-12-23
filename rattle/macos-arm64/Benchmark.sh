#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Performance baseline for the ARM64 macOS backend.
#
# Usage:
#   ./Benchmark.sh [work_dir]
#
# Measures compilation time, memory usage, and binary size for each stage of the pipeline.
# Results are written to stdout and to work_dir/benchmark.txt.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RATTLE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RATTLE="${RATTLE:-$RATTLE_ROOT/build/rattle}"
STAGE="$RATTLE_ROOT/build/stage5"
RUNTIME="$RATTLE_ROOT/compiler/backend/runtime/darwin"
IMAGE="$RATTLE_ROOT/build/cargo/aarch64-apple-darwin/release/image"
WORK="${1:-${TMPDIR:-/tmp}/arm64-benchmark}"

mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT
REPORT="$WORK/benchmark.txt"

echo "ARM64 macOS — Performance Baseline" | tee "$REPORT"
echo "Date: $(date -u +%Y-%m-%dT%H:%M:%SZ)" | tee -a "$REPORT"
echo "Machine: $(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo unknown)" | tee -a "$REPORT"
echo "Cores: $(sysctl -n hw.activecpu 2>/dev/null || echo unknown)" | tee -a "$REPORT"
echo "Memory: $(sysctl -n hw.memsize 2>/dev/null | awk '{printf "%.0f GB", $1/1073741824}' || echo unknown)" | tee -a "$REPORT"
echo "" | tee -a "$REPORT"

# --- Compiler binary ---
echo "## Compiler Binary" | tee -a "$REPORT"
echo "  Size: $(stat -f%z "$RATTLE") bytes" | tee -a "$REPORT"
file "$RATTLE" | sed 's/^/  Format: /' | tee -a "$REPORT"
echo "" | tee -a "$REPORT"

# --- Stage5 artifacts ---
echo "## Stage5 Artifacts" | tee -a "$REPORT"
artifact_count=$(find "$STAGE" -type f 2>/dev/null | wc -l | tr -d ' ')
artifact_size=$(du -sh "$STAGE" 2>/dev/null | awk '{print $1}')
echo "  Count: $artifact_count files" | tee -a "$REPORT"
echo "  Size: $artifact_size" | tee -a "$REPORT"
echo "" | tee -a "$REPORT"

# --- Compilation pipeline benchmark ---
if [ ! -d "$STAGE" ] || [ ! -x "$RATTLE" ]; then
    echo "SKIP: compiler or stage5 not available" | tee -a "$REPORT"
    exit 0
fi

cat > "$WORK/bench.rt" << 'RATTLE'
fn add(a: u8, b: u8) -> u8 {
    a + b
}

fn main() -> u8 {
    add(40, 2)
}
RATTLE

# Build dependency args
IFACE_ARGS=()
OBJECTS=()
while IFS= read -r f; do
    [ -f "$f" ] || continue
    crate_name="$(basename "$f" .interface)"
    IFACE_ARGS+=(--interface "$f")
    cgi="$STAGE/$crate_name.codegen-interface"
    [ -f "$cgi" ] && IFACE_ARGS+=(--codegen-interface "$cgi")
done < <(find "$STAGE" -maxdepth 1 -name '*.interface' -type f 2>/dev/null)

while IFS= read -r f; do
    [ -f "$f" ] || continue
    OBJECTS+=("$f")
done < <(find "$STAGE" -maxdepth 1 -name '*.object' -type f 2>/dev/null)

COMMON=(--library-crates "core,os,access,heap,global,alloc,std" --crate-name bench --target aarch64-macos)

echo "## Pipeline Timing (single program)" | tee -a "$REPORT"

# Stage 1: interface
echo "  [1/4] interface" | tee -a "$REPORT"
/usr/bin/time -l "$RATTLE" interface "${COMMON[@]}" \
    --output "$WORK/bench.interface" \
    --codegen-output "$WORK/bench.codegen-interface" \
    "${IFACE_ARGS[@]}" "$WORK/bench.rt" 2>"$WORK/time_interface.log" || true
grep "real\|maximum resident" "$WORK/time_interface.log" | sed 's/^/    /' | tee -a "$REPORT"

# Stage 2: object
echo "  [2/4] object" | tee -a "$REPORT"
/usr/bin/time -l "$RATTLE" object "${COMMON[@]}" --baseline \
    --output "$WORK/bench.object" \
    "${IFACE_ARGS[@]}" "$WORK/bench.rt" 2>"$WORK/time_object.log" || true
grep "real\|maximum resident" "$WORK/time_object.log" | sed 's/^/    /' | tee -a "$REPORT"

# Stage 3: link
echo "  [3/4] link" | tee -a "$REPORT"
/usr/bin/time -l "$RATTLE" link "${COMMON[@]}" --unproved \
    --output "$WORK/bench.link" \
    "${OBJECTS[@]}" "$WORK/bench.object" 2>"$WORK/time_link.log" || true
grep "real\|maximum resident" "$WORK/time_link.log" | sed 's/^/    /' | tee -a "$REPORT"

# Stage 4: cc
echo "  [4/4] cc (system link)" | tee -a "$REPORT"
CC_ARGS=(-O2 -flto -fPIE -fvisibility=hidden
    -fstack-protector-strong -D_FORTIFY_SOURCE=2
    -fno-common -ftrivial-auto-var-init=zero
    -mmacosx-version-min="${MACOSX_DEPLOYMENT_TARGET:-13.0}"
    -I "$RUNTIME" "$WORK/bench.link"
    "$RUNTIME/entry.c" "$RUNTIME/shim.c" "$RUNTIME/threads.c" "$RUNTIME/native_calls.c")
[ ! -e "$IMAGE" ] || CC_ARGS+=("$IMAGE" -lc++)
/usr/bin/time -l cc "${CC_ARGS[@]}" -o "$WORK/bench" -lSystem 2>"$WORK/time_cc.log" || true
grep "real\|maximum resident" "$WORK/time_cc.log" | sed 's/^/    /' | tee -a "$REPORT"

# Strip local symbols for realistic binary size.
if [ -f "$WORK/bench" ]; then
    strip -x "$WORK/bench"
fi

# --- Runtime execution ---
echo "" | tee -a "$REPORT"
echo "## Runtime Execution" | tee -a "$REPORT"
if [ -x "$WORK/bench" ]; then
    /usr/bin/time -l "$WORK/bench" 2>"$WORK/time_run.log" || true
    echo "  Exit code: $?" | tee -a "$REPORT"
    grep "real\|maximum resident" "$WORK/time_run.log" | sed 's/^/    /' | tee -a "$REPORT"
fi

echo "" | tee -a "$REPORT"

# --- Output sizes ---
echo "## Output Sizes" | tee -a "$REPORT"
for f in "$WORK"/bench.*; do
    [ -f "$f" ] || continue
    name=$(basename "$f")
    size=$(stat -f%z "$f")
    echo "  $name: ${size} bytes" | tee -a "$REPORT"
done
if [ -f "$WORK/bench" ]; then
    size=$(stat -f%z "$WORK/bench")
    echo "  bench (executable): ${size} bytes" | tee -a "$REPORT"
fi
echo "" | tee -a "$REPORT"

# --- Bootstrap timing (from build logs if available) ---
echo "## Bootstrap Stages" | tee -a "$REPORT"
for i in 1 2 3 4 5 6; do
    stage_dir="$RATTLE_ROOT/build/stage$i"
    if [ -d "$stage_dir" ]; then
        count=$(find "$stage_dir" -type f 2>/dev/null | wc -l | tr -d ' ')
        size=$(du -sh "$stage_dir" 2>/dev/null | awk '{print $1}')
        echo "  stage$i: $count files, $size" | tee -a "$REPORT"
    fi
done
echo "" | tee -a "$REPORT"

echo "Report written to $REPORT"
