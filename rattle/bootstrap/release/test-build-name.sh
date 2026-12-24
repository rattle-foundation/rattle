#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# test-build-name.sh: checks which crate name build.sh gives a program, with a stand-in for `rattle` that only
# records its arguments. Needs bash and nothing else; no compiler, no standard library.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/package/std" "$work/programs"
cp "$here/build.sh" "$work/package/build.sh"
touch "$work/package/std/std.rti"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$@" > "$RECORD"\n' > "$work/package/rattle"
chmod +x "$work/package/rattle" "$work/package/build.sh"

failed=0
# check FILE-NAME WANTED-CRATE-NAME
check() {
  touch "$work/programs/$1"
  RECORD=$work/record bash "$work/package/build.sh" "$work/programs/$1" "$work/out" > /dev/null
  local got
  got=$(grep -A1 -x -e '--crate-name' "$work/record" | tail -1)
  local root
  root=$(grep -e "^$got=" "$work/record" | head -1)
  if [ "$got" != "$2" ] || [ -z "$root" ]; then
    echo "FAIL: $1 gave crate name '$got' (wanted '$2')" >&2
    failed=1
  fi
}

check fizzbuzz.rt fizzbuzz
check 01_fizzbuzz.rt _01_fizzbuzz
check 7.rt _7
check my-game.rt my_game
check "two words.rt" two_words
check Self.rt _Self
check super.rt _super
check _.rt app
check hello_world.rt hello_world
[ "$failed" = 0 ] && echo "ok: build.sh names the crate as listed"
exit "$failed"
