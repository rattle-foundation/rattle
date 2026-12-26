#!/usr/bin/env bash
# vm-core-dump-in-checkout: fails if a core dump sits anywhere in the checkout (outside target folders).
set -u
top=$(git rev-parse --show-toplevel) || exit 1
found=$(find "$top" -path '*/target' -prune -o -path '*/.git' -prune -o -type f \( -name core -o -name 'core.[0-9]*' \) -size +1M -print 2>/dev/null)
[ -z "$found" ] || { echo "no-core-in-checkout: core dump(s): $found" >&2; exit 1; }
