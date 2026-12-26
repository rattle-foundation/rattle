#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# stage0.sh --unproved CRATES OUTPUT: compiles crates to an executable, with nothing but antt.
#
# Each line of the file CRATES has a crate's name, its root file and the earlier crates that it uses.
# The first is core, and the last has main. antt reads no files, and frees no memory while it
# evaluates. So each step is a process, which prints a module for later ones.
# A run goes on from where the last one with the same WORK stopped.

set -euo pipefail
shopt -s inherit_errexit

here=$(dirname "$(realpath "$0")") check=
case "${1:-}" in
  --unproved)
    manifest=$(realpath "$2") output=$(realpath "$3")
    rm -f "$output" ;;
  --check)
    # Stops after MIR: it translates the crates named after CRATES, and fails on a refusal that SKIPPED lacks.
    # It is the first part of a build, so it has no rules of its own.
    manifest=$(realpath "$2") check=" ${*:3} "
    [ -n "${SKIPPED:-}" ] && [ $# -ge 3 ] || { echo "error: --check needs SKIPPED and the names of crates" >&2; exit 2; } ;;
  *)
    echo "error: no contract is proved of the MIR, so the first argument has to be --unproved" >&2
    exit 2 ;;
esac
export LC_ALL=C
mapfile -t manifest_lines < "$manifest"
# These names become parts of filenames and AnTT modules, or text in generated terms.
for line in "${manifest_lines[@]}"; do
  read -r -a fields <<< "$line"
  for name in "${fields[0]:-}" "${fields[@]:2}"; do
    if [[ ! $name =~ ^[A-Za-z_][A-Za-z0-9_]*$ || $name == _ ]]; then
      printf 'error: invalid crate name %q\n' "$name" >&2
      exit 2
    fi
  done
done
for list in ${SKIPPED:-} ${UNCOMPILED:-}; do [ -f "$list" ] || { echo "error: there is no file $list" >&2; exit 2; }; done
"$here/../mounts/generate.sh" --check
"$here/../../bootstrap/mounts/generate.sh"
mkdir -p "${WORK:=$(mktemp -d)}/src" && cd "$WORK"

sed "s|: \"\\([.m]\\)|: \"$here/../\\1|; s|\"RattleReference\"|\"Build\"|
  s|\"mounts\": {|& \"RattleReference\": \"$here/..\", \"RattleStage0\": \"$here\",\
 \"RattleMini\": \"$here/../../bootstrap/backend\", \"RattleMiniProof\": \"$here/../../bootstrap/proof\",\
 $(for it in link linux object; do printf '"Rattle.%s": "%s",' $it "$here/../../build/mounts/$it"; done)|" "$here/../antt-project.json" > antt-project.json
touch src/Lib.antt
export imports=$here/imports
source "$here/../../bootstrap/modules.sh"

# The backend's proof comes first, so that a broken one doesn't wait for the front end.
[ "$check" ] || "$ANTT" check --step-limit 400000000000 --memory-limit 256GiB "$here/../../bootstrap/proof/src/Theorem.antt" > proof.log 2>&1 ||
  { cat proof.log >&2; exit 1; }

# Writes "104 ∷ 105 ∷" as 'text "hi" ++', which antt checks and loads several times faster.
with_strings() {
  awk 'function flush() { if (run != "") printf "text \"%s\" ++ ", run; run = "" }
    BEGIN {
      RS = " "
      for (code = 32; code < 127; code++) spelled[code] = sprintf("%c", code)
      spelled[10] = "\\n"; spelled[34] = "\\\""; spelled[92] = "\\\\"
    }
    held != "" && $0 == "∷" { run = run spelled[held]; held = ""; last = $0; next }
    held != "" { flush(); printf "%s ", held; held = "" }
    {
      word = $0
      starts = sub(/^\(+/, "", word)
      if (word in spelled && (starts || last == "∷" || last == "=")) {
        if (starts) { flush(); printf "%s", substr($0, 1, length($0) - length(word)) }
        held = word
      } else { flush(); printf "%s ", $0 }
      last = $0
    }'
}

# step NAME TYPE [MODULE...]: evaluates a term once, for later steps to use.
step() {
  evaluate "$@"
  [ -e "src/$1.antt" ] || sed 's/ {s = [^{}]*}//g' "$1" |
    if [[ $2 =~ ^(Parsed|Part|Named)$ ]]; then with_strings; else cat; fi | define "$1" "$2"
}

bytes() { echo "joined [ $(od -An -v -tu1 -w64 | sed -E 's/ +/, /g; s/^,(.*)/[\1 ],/') ]"; }

texts() { for word; do printf 'text "%s" ∷ ' "$word"; done; echo '[]'; }

# pieces NAME ROOT: lists a crate's files, each with its module's path. A huge line is cut between constants.
pieces() {
  local root file count=0
  root=$(cd "$(dirname "$manifest")" && realpath -e --no-symlinks "$2")
  find "${root%/*}" -name '*.rt' -printf '%P\n' | sort | while read -r file; do
    [ "$file" = "${root##*/}" ] && module= || module=${file%.rt}
    awk -v stem="pieces/$1.$((count += 1))." -v module="${module//\// }" '
      function start() { close(out); out = stem (++n); printf "" > out; print out, module }
      BEGIN { start() }
      {
        while (length($0) > 40000 && (at = index($0, "; pub const "))) {
          print substr($0, 1, at) > out
          start()
          $0 = substr($0, at + 2)
        }
        print > out
      }' "${root%/*}/$file"
  done
}

# Syntax, in batches of a crate's files.
mkdir -p pieces
for line in "${manifest_lines[@]}"; do
  read -r name root _ <<< "$line"
  batch=100 size=0
  : > "Syntax${batch}_$name.list"
  pieces "$name" "$root" | while read -r piece module; do
    ((size < 30000)) || { batch=$((batch + 1)) size=0; : > "Syntax${batch}_$name.list"; }
    size=$((size + $(wc -c < "$piece")))
    echo "$piece $module" >> "Syntax${batch}_$name.list"
  done
done

parse() {
  local sources
  sources=$(while read -r piece module; do echo "($(texts $module), $(bytes < "$piece")),"; done < "$1.list")
  echo "parse_pieces [ $sources ]" | step "$1" Parsed
  "$ANTT" check --step-limit 400000000000 "src/$1.antt" > "$1.log" 2>&1 || { cat "$1.log" >&2; exit 255; }
}
export -f with_strings step bytes texts parse
echo "syntax: $(ls Syntax*.list | wc -l) batches" >&2
ls Syntax*.list | sed 's/\.list$//' | each parse

# Names, a crate at a time.
limits="(record { max_type_depth = ${MAX_TYPE_DEPTH:-DEFAULT_TYPE_DEPTH} })"
effort="(record { search_depth = ${SEARCH_DEPTH:-DEFAULT_SEARCH_DEPTH};
  max_macro_depth = ${MAX_MACRO_DEPTH:-DEFAULT_MACRO_DEPTH} })"
every='(λ _. no_item)' items="(no_items $limits $effort)" crates=()
for line in "${manifest_lines[@]}"; do
  read -r name root dependencies <<< "$line"
  echo "names: $name" >&2
  syntax=$(ls Syntax???_"$name".list | sed 's/\.list$//') parts=
  crate="$items (record { name = text \"$name\"; dependencies = $(texts $dependencies); files = [] })
    (files_of ($(list $syntax)))"

  # Expanding all of a crate's own macros in one process may take too much memory.
  if grep -qs macro_rules! "pieces/$name".*; then
    for ((part = 1; ; part++)); do
      echo "read_part 600 $crate ($(list $parts))" | step "Part${part}_$name" Part $syntax $parts "${crates[@]}"
      parts+=" Part${part}_$name"
      ! grep -q '^record {failures = \[\]; unread = none' "Part${part}_$name" || break
    done
  fi
  if (($(cat "pieces/$name".* | wc -c) < 400000)); then
    echo "name_crate $crate ($(list $parts))" | step "Crate_$name" Named $syntax $parts "${crates[@]}"
  else
    echo "import_crate $crate ($(list $parts))" | step "Imported_$name" Named $syntax $parts "${crates[@]}"
    echo "finish_crate $items Imported_$name" | step "Crate_$name" Named "Imported_$name" "${crates[@]}"
  fi

  crates+=("Crate_$name")
  every="(then_named $every Crate_$name)" items="(items_of $every Crate_$name)"
done
echo "$items" | define Every Items "${crates[@]}"

# MIR, in batches of items.
translate() {
  local first last name
  read -r first last name <<< "$1"
  echo "translate_batch Seen_$name $first $last" | step "Mir$first" Translated "Seen_$name"
}
export -f step translate

echo "batch_ends ${SOURCE_BYTES:-6000} Every" | evaluate Ends 'List ℕ' Every
cuts=(0 $(grep -oE '[0-9]+' Ends))
echo "MIR: $((${#cuts[@]} - 1)) batches" >&2

# A process pays for each module that it imports, so a batch gets only the crates below its own.
declare -A below starts
for line in "${manifest_lines[@]}"; do
  read -r name root dependencies <<< "$line"
  wanted=" ${crates[0]} Crate_$name $(for it in $dependencies; do echo -n "${below[$it]} "; done)"
  every='(λ _. no_item)' below[$name]=
  for crate in "${crates[@]}"; do
    if [[ $wanted = *" $crate "* ]]; then every="(then_named $every $crate)" below[$name]+=" $crate"; fi
  done
  echo "items_of $every Crate_$name" | define "Seen_$name" Items ${below[$name]}
  starts[$(head -c 200 "Crate_$name" | sed -En '1s/^[^=]*= \[\]; count = ([0-9]+).*/\1/p')]=$name
done

for ((i = 1; i < ${#cuts[@]}; i++)); do
  name=${starts[${cuts[i - 1]}]:-$name}
  [ -z "$check" ] || [[ $check = *" $name "* ]] || continue
  echo "${cuts[i - 1]} ${cuts[i]} $name"
done > batches
# A crate that is asked for and not translated would pass the check unseen.
for name in $check; do
  grep -q " $name\$" batches || { echo "error: nothing to translate for the crate $name" >&2; exit 2; }
done
each translate < batches

# Each line has a skipped item's id, its path and the reason.
{ grep -ho 'skipped = [^[][^;]*' src/Mir*.antt || [ $? = 1 ]; } | sed -E 's/\(([0-9]+),/\n\1/g' | awk '
  $1 ~ /^[0-9]+$/ {
    path = ""
    for (i = 2; $i != "[]," && i < NF; i += 2) path = path sprintf("%c", $i + 0)
    print "skipped", $1, path ":", (split($0, quoted, "\"") > 1 ? quoted[2] : "out of fuel")
  }' | tee skipped >&2

# unlisted LIST FILE: the lines of FILE that LIST lacks, or has less often.
unlisted() { [ -z "$1" ] || comm -13 <(sort "$1") <(sort "$2") | sed "s|^|error: ${1##*/} lacks |"; }
# A function whose body is refused changes no look-up, and one that is needed is missing or uncompiled.
cut -d' ' -f3- skipped | awk '/: its header is refused$/ || !/::_*[a-z][A-Za-z0-9_]*: /' > skipped.paths
if [ "$check" ]; then
  refused=$(unlisted "$SKIPPED" skipped.paths)
  [ -z "$refused" ] || { echo "$refused" >&2; exit 1; }
  echo "check: nothing that a build from source needs to have translated was refused in:$check" >&2
  exit 0
fi

# search LOW HIGH: a binary search for the batch that has the item `id`.
search() {
  local middle=$((($1 + $2) / 2))
  if (($1 == middle)); then echo "Mir${cuts[middle]}"; return; fi
  echo "(elim (id < ${cuts[middle]}) [ true ↦ $(search "$1" $middle) | false ↦ $(search $middle "$2") ])"
}
echo "built_in_traits Every" | step BuiltIn 'List (List ℕ × ℕ)' Every
echo "definers Every" | step Definers 'List (ℕ × ℕ)' Every
echo "main_id Every" | evaluate Main ℕ Every
echo "program_of $limits BuiltIn Definers $(cat Main) (λ id. $(search 0 $((${#cuts[@]} - 1))))" |
  define Whole Source BuiltIn Definers $(printf 'Mir%s ' "${cuts[@]:0:${#cuts[@]}-1}")

# The program has every static, even one that only uncompiled code names. The backend wants their ids out of order.
{ grep -oh 'of_static record {id = [0-9]*' src/Mir*.antt || [ $? = 1 ]; } |
  awk '{ print NR * 7919 % 10007, $NF }' | sort -n | cut -d' ' -f2 > statics

"$here/../../bootstrap/assemble.sh" made

# The functions that weren't compiled. One whose MIR faults would leave the theorem with nothing to say.
rm -f Uncompiled
echo "paths_of Every ($(list $(sed -En 's/^function_item \(callee ([0-9]+) .*/\1/p' stubs)))" | evaluate Uncompiled 'List (List ℕ)' Every
tr -d '\n' < Uncompiled | awk -v RS='[]]' '{ path = ""; for (i = 1; i <= NF; i++) if (sub(/^\(*/, "", $i) && $i ~ /^[0-9]+$/) path = path sprintf("%c", $i + 0) }
  path != "" { print path }' | sort -u > uncompiled
sed 's/^/not compiled: /' uncompiled >&2

missing=$(unlisted "${SKIPPED:-}" skipped.paths; unlisted "${UNCOMPILED:-}" uncompiled)
[ -z "$missing" ] || { echo "$missing" >&2; exit 1; }
mv made "$output"
