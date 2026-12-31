#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Tests cargo rattle on copies of this folder: it takes the package here, and refuses each thing that a package can't have.
# It analyzes rules and runs none of them, so it needs no built compiler. $BAZEL is the command, `bazel` by default.
set -euo pipefail

here=$(realpath "$(dirname "$0")")
rattle=$(realpath "$here/../..")
work=$(mktemp -d)
bazel() { command "${BAZEL:-bazel}" "$@"; }
trap 'cd "$work/copy" && bazel clean --expunge 2> /dev/null; rm -rf "$work"' EXIT
mkdir "$work/copy"
cd "$work/copy"
failed=0 refused=0

# again: a fresh copy of this folder
again() {
  find . -mindepth 1 -delete
  cp -r "$here/." .
  sed -i "s|path = \"../..\"|path = \"$rattle\"|" MODULE.bazel
  name=larger
}

# takes WHAT COMMAND..: it succeeds and prints the line WHAT.
takes() {
  "${@:2}" > "$work/out" 2> "$work/errors" && grep -qxF -- "$1" "$work/out" ||
    { echo "should print: $1"; cat "$work/out"; grep -E '^(ERROR|Error)|Error in' "$work/errors" || true; failed=1; }
}

# refuses MESSAGE EDIT: after this edit to a copy, reading the package fails and says so.
refuses() {
  again
  eval "$2"
  refused=$((refused + 1))
  ! bazel query "@$name//..." > "$work/out" 2> "$work/errors" && grep -qF -- "$1" "$work/errors" ||
    { echo "after: $2"; echo "should say: $1"; cat "$work/out"; grep -E '^ERROR|Error in' "$work/errors" || true; failed=1; }
}

# crate KEY JSON, package KEY JSON, program KEY JSON: sets a key of a manifest. Without JSON, the key goes.
set_key() { python3 -c '
import json, sys
file, path, key, *value = sys.argv[1:]
manifest = there = json.load(open(file))
for step in path.split(): there = there[step]
if value: there[key] = json.loads(value[0])
else: del there[key]
json.dump(manifest, open(file, "w"))' "$@"; }
crate() { set_key larger/Rattle.json "crates larger" "$@"; }
package() { set_key larger/Rattle.json "" "$@"; }
program() { set_key Rattle.json "packages larger" "$@"; }
rename() { name=$1; sed -i "s/\"larger\"/\"$name\"/" Rattle.json MODULE.bazel; }

# pack OUT FOLDER ENTRY...: zips larger/ as FOLDER/, with its links as links, and adds each ENTRY: NAME=TEXT, or NAME->TARGET for a link.
pack() { python3 -c '
import os, sys, zipfile
out, folder, *more = sys.argv[1:]
def link(z, name, target):
    info = zipfile.ZipInfo(name)
    info.external_attr = 0o120777 << 16
    z.writestr(info, target)
with zipfile.ZipFile(out, "w") as z:
    for here, dirs, files in os.walk("larger"):
        for name in dirs + files:
            path = os.path.join(here, name)
            entry = folder + "/" + path[len("larger/"):]
            if os.path.islink(path): link(z, entry, os.readlink(path))
            elif os.path.isfile(path): z.write(path, entry)
    for it in more:
        if "->" in it: link(z, *it.split("->", 1))
        else: z.writestr(*it.split("=", 1))' "$@"; }
# zipped FILE: the program takes the package from FILE by a `file:` URL, with its sum, and its folder goes.
zipped() { sum=$(sha256sum "$1" | cut -d' ' -f1); rm -r larger; program path; program url "\"file://$1\""; program sha256 "\"$sum\""; }
# by_url ENTRY...: zipped, from larger/ as larger-0.1.0/ and these entries.
by_url() { pack "$work/larger.zip" larger-0.1.0 "$@"; zipped "$work/larger.zip"; }
zeros=$(printf '%064d' 0)

again
takes '@larger//larger:larger' bazel query @larger//...
takes '@larger//larger_again:larger_again' bazel query @larger//...
takes '  deps = ["@rattle//library/core:core", "@rattle//library/std:std", "@larger//larger:larger"],' \
  bazel query --output=build @larger//larger_again
bazel build --nobuild :program 2> "$work/errors" || { echo 'should analyze :program'; tail -20 "$work/errors"; failed=1; }

# An edit in a local package is seen, and so is a new file. A file that isn't a source isn't there.
echo '// edited' >> larger/src/lib.rt
bazel build :seen 2> /dev/null
takes '// edited' cat bazel-bin/seen.txt
echo '// new' > larger/src/new.rt
echo '// text' > larger/src/new.txt
bazel build :seen 2> /dev/null
takes '// new' cat bazel-bin/seen.txt
mkdir larger/lemmas
echo '-- new folder' > larger/lemmas/New.antt
bazel build :seen 2> /dev/null
takes '-- new folder' cat bazel-bin/seen.txt
! grep -qF '// text' bazel-bin/seen.txt || { echo 'should not see new.txt'; failed=1; }
# One that a source names is there, as for `include_str!("new.txt")`.
echo '// "new.txt"' >> larger/src/new.rt
bazel build :seen 2> /dev/null
takes '// text' cat bazel-bin/seen.txt

# The same package as a zip, with a `file:` URL, gives the same targets and sources.
again
bazel query --output=build @larger//... > "$work/folder.build" 2> /dev/null
bazel build :seen 2> /dev/null && cp bazel-bin/seen.txt "$work/folder.seen"
again
by_url
takes '@larger//larger:larger' bazel query @larger//...
bazel query --output=build @larger//... > "$work/zip.build" 2> /dev/null
bazel build --nobuild :program 2> "$work/errors" || { echo 'should analyze :program from a zip'; tail -20 "$work/errors"; failed=1; }
bazel build :seen 2> /dev/null
cmp -s "$work/folder.build" "$work/zip.build" || { echo 'a zip should give the targets of the folder'; diff "$work/folder.build" "$work/zip.build" || true; failed=1; }
cmp -s "$work/folder.seen" bazel-bin/seen.txt || { echo 'a zip should give the sources of the folder'; failed=1; }
! grep -qF -e "$sum" -e "$work/larger.zip" MODULE.bazel.lock || { echo 'the lock file should not have what the program says'; failed=1; }

# An entry outside the package's folder is skipped, whatever its name, and nothing outside of the crates' folders is loaded.
again
by_url '../escaped1.txt=x' 'larger-0.1.0/../../escaped2.txt=x' 'larger-0.1.0/../../../../../../../../../../../../tmp/escaped3.txt=x' '/escaped4.txt=x' \
  'other/BUILD.bazel=x' 'larger-0.1.0/BUILD.bazel=load("//:no.bzl", "x")' 'larger-0.1.0/deep/BUILD=load("//:no.bzl", "x")' 'larger-0.1.0/rules.bzl=oops'
takes '@larger//larger:larger' bazel query @larger//...
landed=$(find / /tmp "$work" "$(bazel info output_base 2> /dev/null)/external" -maxdepth 6 -name 'escaped?.txt' 2> /dev/null || true)
[ -z "$landed" ] || { echo "no entry should land outside, but: $landed"; failed=1; }

# Files
refuses 'src/BUILD.bazel is a file for Bazel' 'touch larger/src/BUILD.bazel'
refuses 'specs/deep/BUILD is a file for Bazel' 'mkdir larger/specs/deep; touch larger/specs/deep/BUILD'
refuses 'src/Build.Bazel is a file for Bazel' 'touch larger/src/Build.Bazel'
refuses 'proofs/rules.bzl is a file for Bazel' 'touch larger/proofs/rules.bzl'
refuses 'src/link.rt is a symbolic link' 'ln -s /etc/hostname larger/src/link.rt'
refuses 'src/link.rt is a symbolic link' 'ln -s lib.rt larger/src/link.rt'
refuses 'src/link.rt is missing, or is a symbolic link to nothing' 'ln -s nowhere larger/src/link.rt'
refuses 'src/more is a symbolic link' 'ln -s ../specs larger/src/more'
refuses 'lemmas is a symbolic link' 'ln -s specs larger/lemmas'
refuses 'lemmas is missing, or is a symbolic link to nothing' 'ln -s nowhere larger/lemmas'
refuses 'again is a symbolic link' 'mv larger/again moved; ln -s ../moved larger/again'
refuses 'Rattle.json is a symbolic link' 'mv larger/Rattle.json moved.json; ln -s ../moved.json larger/Rattle.json'
refuses 'has no Rattle.json' 'rm larger/Rattle.json'

# Paths
refuses 'needs a `path` in its package' 'crate path '\''"../src"'\'
refuses 'needs a `path` in its package' 'crate path '\''"/tmp"'\'
refuses 'needs a `path` in its package' 'crate path '\''"again/../again"'\'
refuses 'needs a `path` in its package' 'crate path 1'
refuses 'nowhere is missing' 'crate path '\''"nowhere"'\'
refuses 'which is no folder' 'crate path '\''"src/lib.rt"'\'

# Keys and their values
refuses 'is not valid JSON' 'echo "{" > larger/Rattle.json'
refuses 'unknown key `proved`' 'crate proved false'
refuses 'unknown key `cc_deps`' 'crate cc_deps "[]"'
refuses 'unknown key `rust_deps`' 'crate rust_deps "[]"'
refuses 'unknown key `packages`' 'package packages "{}"'
refuses 'unknown key `url`' 'package url '\''"https://example.com/larger.zip"'\'
refuses 'unknown key `sha256`' 'package sha256 '\''"'"$zeros"'"'\'
refuses 'needs `path`' 'crate path'
refuses 'needs `version`' 'package version'
refuses '`threads` of the crate `larger`' 'crate threads '\''"1"'\'
refuses '`threads` of the crate `larger`' 'crate threads 0'
refuses '`threads` of the crate `larger`' 'crate threads 1.5'
refuses '`threads` of the crate `larger`' 'crate threads 9999999999'
refuses '`const_eval` of the crate `larger`' 'crate const_eval 1'
refuses '`axioms` of the crate `larger`' 'crate axioms '\''"Prim.Axiom.lem"'\'
refuses 'text without quotes' 'crate axioms '\''["a\"], proved = False, unproved = [\"b"]'\'
refuses 'text without quotes' 'crate unproved '\''["a\\"]'\'
refuses 'text without quotes' 'crate unproved '\''["a\nb"]'\'
refuses 'text without quotes' 'crate unproved "[1]"'
refuses 'text without quotes' 'crate deps "[[]]"'
refuses 'text without quotes' 'package rattle '\''"a\"b"'\'
refuses '`crates` of' 'package crates "{}"'

# Archives
refuses 'could not be downloaded' 'by_url; program sha256 "\"$zeros\""'
refuses 'could not be downloaded' 'by_url; program url '\''"file:///nowhere/larger.zip"'\'
refuses 'needs a `sha256`, with its `url`' 'by_url; program sha256'
refuses '64 lowercase hex digits' 'by_url; program sha256 "\"$(tr a-f A-F <<< "$sum")\""'
refuses '64 lowercase hex digits' 'by_url; program sha256 "\"${sum:0:63}\""'
refuses '64 lowercase hex digits' 'by_url; program sha256 "\"${sum}0\""'
refuses '64 lowercase hex digits' 'by_url; program sha256 1'
refuses 'has a `path` and a `url`' 'by_url; program path '\''"larger"'\'
refuses 'needs a `path` or a `url`' 'by_url; program url'
refuses 'has a `sha256`, which goes with a `url`' 'program sha256 "\"$zeros\""'
refuses 'has to start with https://' 'by_url; program url '\''"http://example.com/larger.zip"'\'
refuses 'has to start with https://' 'by_url; program url '\''"ftp://example.com/larger.zip"'\'
refuses 'has to start with https://' 'by_url; program url '\''"file:larger.zip"'\'
refuses 'text without quotes' 'by_url; program url 1'
refuses 'has no Rattle.json' 'rm larger/Rattle.json; by_url'
refuses 'asks for larger' 'package name '\''"other"'\''; by_url'
refuses 'was given, but not found' 'pack "$work/other.zip" other-0.1.0; zipped "$work/other.zip"'
refuses 'was given, but not found' 'pack "$work/other.zip" ../larger-0.1.0; zipped "$work/other.zip"'
refuses 'Error extracting' 'echo junk > "$work/junk.zip"; zipped "$work/junk.zip"'
refuses 'Error extracting' 'tar czf "$work/larger.zip" larger; zipped "$work/larger.zip"'
refuses 'a package can have' 'head -c 33554433 /dev/zero > "$work/big.zip"; zipped "$work/big.zip"'
refuses 'src/BUILD.bazel is a file for Bazel' 'touch larger/src/BUILD.bazel; by_url'
refuses 'proofs/rules.bzl is a file for Bazel' 'touch larger/proofs/rules.bzl; by_url'
refuses 'src/Build.Bazel is a file for Bazel' 'touch larger/src/Build.Bazel; by_url'
refuses 'specs/deep/BUILD is a file for Bazel' 'mkdir larger/specs/deep; touch larger/specs/deep/BUILD; by_url'
refuses 'src/BUILD is a file for Bazel' 'by_url larger-0.1.0/src/BUILD=x'
refuses 'src/link.rt is a symbolic link' 'ln -s lib.rt larger/src/link.rt; by_url'
refuses 'src/link.rt is missing, or is a symbolic link to nothing' 'ln -s /etc/hostname larger/src/link.rt; by_url'
refuses 'src/link.rt is missing, or is a symbolic link to nothing' 'by_url larger-0.1.0/src/link.rt-\>/etc/hostname'
refuses 'src/link.rt is missing, or is a symbolic link to nothing' 'by_url larger-0.1.0/src/link.rt-\>nowhere'
refuses 'Zip entries cannot refer to files outside of their directory' 'ln -s ../../../../etc/hostname larger/src/link.rt; by_url'
refuses 'src/more is a symbolic link' 'ln -s ../specs larger/src/more; by_url'
refuses 'lemmas is a symbolic link' 'ln -s specs larger/lemmas; by_url'
refuses 'Rattle.json is a symbolic link' 'mv larger/Rattle.json larger/moved.json; ln -s moved.json larger/Rattle.json; by_url'
refuses 'needs a `path` in its package' 'crate path '\''"../src"'\''; by_url'
refuses 'again is a symbolic link' 'mv larger/again larger/moved; ln -s moved larger/again; by_url'

# A package that requires another: its crates may name the other's, and the program has to list it.
# needs VERSION: larger requires base 0.1.0, and the program lists VERSION of it.
needs() {
  mkdir -p base/src
  echo 'pub fn one() -> u32 { 1 }' > base/src/lib.rt
  echo '{"name": "base", "version": "'"$1"'", "crates": {"base": {"path": "."}}}' > base/Rattle.json
  set_key Rattle.json "packages" base '{"version": "'"$1"'", "path": "base"}'
  package requires '{"base": "0.1.0"}'
  crate deps '["std", "base"]'
  sed -i 's/^use_repo(crates, "larger")$/use_repo(crates, "base", "larger")/' MODULE.bazel
}
for version in 0.1.0 0.1.7; do
  again
  needs "$version"
  takes '  deps = ["@rattle//library/core:core", "@rattle//library/std:std", "@base//base:base"],' bazel query --output=build @larger//larger
  bazel build --nobuild @larger//larger 2> "$work/errors" || { echo "should analyze larger with base $version"; tail -20 "$work/errors"; failed=1; }
done
listed='and `packages` of @@//:Rattle.json has'
refuses "requires base 0.1.0, $listed no such package" 'needs 0.1.0; set_key Rattle.json "packages" base
  sed -i "s/^use_repo(crates, \"base\", /use_repo(crates, /" MODULE.bazel'
refuses "requires base 0.1.0, $listed version 0.0.9" 'needs 0.0.9'
refuses "requires base 0.1.0, $listed version 0.2.0" 'needs 0.2.0'
refuses "requires base 0.1.0, $listed version 1.1.0" 'needs 1.1.0'
refuses '`requires` of' 'needs 0.1.0; package requires "[]"'
refuses 'has to name other packages' 'needs 0.1.0; package requires '\''{"larger": "0.1.0"}'\'
refuses 'has to name other packages' 'needs 0.1.0; package requires '\''{"../base": "0.1.0"}'\'
refuses 'a version of three numbers' 'needs 0.1.0; package requires '\''{"base": "0.1"}'\'
refuses 'nor of a package in `requires`' 'needs 0.1.0; package requires "{}"'
refuses 'nor of a package in `requires`' 'needs 0.1.0; crate deps '\''["std", "base", "basement"]'\'
refuses 'nor of a package in `requires`' 'needs 0.1.0; crate deps '\''["std", "base", "base_x:y"]'\'
# Two packages that require each other for their tests can't be built by Bazel, as each library names its tests. The
# message says which crates, packages and field. The names of the crates are read without the other's build files, so
# there is no cycle of repositories, which would hide the message.
# mutual A B: larger requires base and names it in A, and base requires larger and names it in B.
mutual() {
  needs 0.1.0
  crate deps '["std"]'
  crate "$1" '["base"]'
  set_key base/Rattle.json "" requires '{"larger": "0.1.0"}'
  set_key base/Rattle.json "crates base" "$2" '["larger"]'
}
refuses 'in `test_deps`, and they lead back to each other' 'mutual test_deps test_deps'
refuses 'the crate `larger` of the package `larger` names `base` of the package `base` in `test_deps`' 'mutual test_deps deps'
refuses 'the crate `base` of the package `base` names `larger` of the package `larger` in `test_deps`' 'mutual deps test_deps'

# As in Cargo, a crate may be named in `deps` and in `test_deps`: the tests' target takes it once.
again
needs 0.1.0
crate deps '["std", "base"]'
crate test_deps '["base", "std"]'
bazel build --nobuild @larger//larger:larger @larger//larger:larger.tests 2> "$work/errors" || { echo 'should analyze a crate that is in `deps` and in `test_deps`'; tail -20 "$work/errors"; failed=1; }

# A requirement that says which project it means, `{"version", "from"}`, as `cargo rattle publish` writes it.
again
needs 0.1.0
package requires '{"base": {"version": "0.1.0", "from": "github.com/someone/base"}}'
takes '  deps = ["@rattle//library/core:core", "@rattle//library/std:std", "@base//base:base"],' bazel query --output=build @larger//larger
set_key Rattle.json "packages base" from '"github.com/someone/base"'
takes '  deps = ["@rattle//library/core:core", "@rattle//library/std:std", "@base//base:base"],' bazel query --output=build @larger//larger
from='needs 0.1.0; package requires '\''{"base": {"version": "0.1.0", "from": "github.com/someone/base"}}'\'
refuses 'requires base from github.com/someone/base, and `packages` of @@//:Rattle.json has it from github.com/other/base' \
  "$from"'; set_key Rattle.json "packages base" from '\''"github.com/other/base"'\'
refuses 'requires base 0.1.0, and `packages` of @@//:Rattle.json has version 0.2.0' \
  'needs 0.2.0; package requires '\''{"base": {"version": "0.1.0", "from": "github.com/someone/base"}}'\'
# An archive says nothing about its project, so its entry needs the `from`. A `path` entry without one was taken above.
refuses 'has it by a `url` without `from`. Add the line `"from": "github.com/someone/base"` to its entry' \
  "$from"'
  mv base base-0.1.0; python3 -m zipfile -c "$work/base.zip" base-0.1.0; rm -r base-0.1.0
  set_key Rattle.json "packages base" path
  set_key Rattle.json "packages base" url "\"file://$work/base.zip\""
  set_key Rattle.json "packages base" sha256 "\"$(sha256sum "$work/base.zip" | cut -d" " -f1)\""'
refuses 'needs `from`' 'needs 0.1.0; package requires '\''{"base": {"version": "0.1.0"}}'\'
refuses 'unknown key `url`' 'needs 0.1.0; package requires '\''{"base": {"version": "0.1.0", "from": "github.com/someone/base", "url": "x"}}'\'
refuses 'cannot include a protocol' 'needs 0.1.0; package requires '\''{"base": {"version": "0.1.0", "from": "https://github.com/someone/base"}}'\'
refuses 'has `requires`, which a Bazel build does not support yet' 'set_key Rattle.json "" requires "{}"'

# A required package's crate need not be named after it, and two requirements can't both bring the one that is named.
# brings CRATE: base, which larger requires, has the crate CRATE, and larger names it.
brings() {
  needs 0.1.0
  echo '{"name": "base", "version": "0.1.0", "crates": {"'"$1"'": {"path": "."}}}' > base/Rattle.json
  crate deps '["std", "'"$1"'"]'
}
again
brings csr
takes '  deps = ["@rattle//library/core:core", "@rattle//library/std:std", "@base//csr:csr"],' bazel query --output=build @larger//larger
bazel build --nobuild @larger//larger 2> "$work/errors" || { echo 'should analyze larger with the crate csr of base'; tail -20 "$work/errors"; failed=1; }
refuses 'nor of a package in `requires`' 'brings csr; crate deps '\''["std", "base"]'\'
refuses 'a crate of Rattle'"'"'s library and also one of the package `base`' 'brings arena'
refuses 'which the packages `base` and `other` of `requires` both have' 'brings csr
  mkdir -p other/src; echo "pub fn two() -> u32 { 2 }" > other/src/lib.rt
  echo '\''{"name": "other", "version": "0.1.0", "crates": {"csr": {"path": "."}}}'\'' > other/Rattle.json
  set_key Rattle.json "packages" other '\''{"version": "0.1.0", "path": "other"}'\''
  package requires '\''{"base": "0.1.0", "other": "0.1.0"}'\''
  sed -i "s/^use_repo(crates, \"base\", /use_repo(crates, \"base\", \"other\", /" MODULE.bazel'
refuses 'requires base from github.com/' 'needs 0.1.0
  package requires '\''{"base": {"version": "0.1.0", "from": "github.com/someone/base"}}'\''
  mkdir -p other/src; echo "pub fn two() -> u32 { 2 }" > other/src/lib.rt
  echo '\''{"name": "other", "version": "0.1.0", "crates": {"other": {"path": "."}}, "requires": {"base": {"version": "0.1.0", "from": "github.com/other/base"}}}'\'' > other/Rattle.json
  set_key Rattle.json "packages" other '\''{"version": "0.1.0", "path": "other"}'\''
  sed -i "s/^use_repo(crates, \"base\", /use_repo(crates, \"base\", \"other\", /" MODULE.bazel'

# Names and versions
refuses 'neither a crate of its package nor of Rattle' 'crate deps '\''["@evil//:x"]'\'
refuses 'neither a crate of its package nor of Rattle' 'crate test_deps '\''["compiler"]'\'
# A package's crates do not need the package name as a prefix (RFC 0000 / #706).
again
package crates '{"other": {"path": ".", "deps": ["std"]}, "larger___again": {"path": "again", "deps": ["std", "other"]}}'
takes '@larger//other:other' bazel query @larger//...
takes '@larger//larger___again:larger___again' bazel query @larger//...
refuses 'a name of lowercase letters, digits and underscores' 'package crates '\''{"larger_/../../x": {"path": "."}}'\'
refuses 'a name of lowercase letters, digits and underscores' 'package crates '\''{"": {"path": "."}}'\'
refuses 'a name of lowercase letters, digits and underscores' 'package crates '\''{"_other": {"path": "."}}'\'
refuses 'a name of lowercase letters, digits and underscores' 'package crates '\''{"2other": {"path": "."}}'\'
refuses 'a name of lowercase letters, digits and underscores' 'package crates '\''{"Other": {"path": "."}}'\'
refuses 'a name of lowercase letters, digits and underscores' 'package crates '\''{"other-one": {"path": "."}}'\'
refuses 'the name of a device of Windows' 'package crates '\''{"con": {"path": "."}}'\'
refuses 'the name of a device of Windows' 'package crates '\''{"nul": {"path": "."}}'\'
refuses 'before `___`' 'package crates '\''{"http___codec": {"path": "."}}'\'
refuses 'before `___`' 'package crates '\''{"larger___": {"path": "."}}'\'
refuses 'before `___`' 'package crates '\''{"larger____codec": {"path": "."}}'\'
refuses 'before `___`' 'package crates '\''{"larger___a___b": {"path": "."}}'\'
refuses 'before `___`' 'package crates '\''{"larger___a__b": {"path": "."}}'\'
refuses 'before `___`' 'package crates '\''{"larger___a_": {"path": "."}}'\'
# A package whose normalized name contains `___` can still declare its own and qualified crates.
again
rename owner---parser
package name '"owner---parser"'
package crates '{"owner___parser": {"path": ".", "deps": ["std"]}, "owner___parser___codec": {"path": "again", "deps": ["std", "owner___parser"]}}'
takes '@owner---parser//owner___parser:owner___parser' bazel query @owner---parser//...
takes '@owner---parser//owner___parser___codec:owner___parser___codec' bazel query @owner---parser//...
refuses 'before `___`' 'rename owner---parser; package name '\''"owner---parser"'\''; package crates '\''{"owner___other": {"path": "."}}'\'
refuses 'asks for larger' 'package name '\''"other"'\'
refuses 'asks for 0.2.0' 'program version '\''"0.2.0"'\'
refuses 'a version of three numbers' 'program version '\''"0.1"'\'
refuses 'a version of three numbers' 'program version '\''"0.01.0"'\'
refuses 'a version of three numbers' 'program version 1'
# Package names with dashes and underscores normalize dashes to underscores for crate names.
again
rename larger-one
package name '"larger-one"'
package crates '{"larger_one": {"path": ".", "deps": ["std"]}, "larger_one_again": {"path": "again", "deps": ["std", "larger_one"]}}'
takes '@larger-one//larger_one:larger_one' bazel query @larger-one//...
takes '@larger-one//larger_one_again:larger_one_again' bazel query @larger-one//...

again
rename larger_one
package name '"larger_one"'
package crates '{"larger_one": {"path": ".", "deps": ["std"]}, "larger_one_again": {"path": "again", "deps": ["std", "larger_one"]}}'
takes '@larger_one//larger_one:larger_one' bazel query @larger_one//...
takes '@larger_one//larger_one_again:larger_one_again' bazel query @larger_one//...

refuses 'a name of lowercase letters, digits, underscores and dashes' 'rename larger.one'
refuses 'invalid user-provided repo name' 'rename _larger'
refuses 'invalid user-provided repo name' 'rename -larger'
refuses 'a name of lowercase letters, digits, underscores and dashes' 'rename Larger'
refuses 'a name of lowercase letters, digits, underscores and dashes' 'rename 2larger'
refuses 'both normalize to the crate name `a_b`' 'set_key Rattle.json "packages" "a-b" '\''{"version": "0.1.0", "path": "larger"}'\''; set_key Rattle.json "packages" "a_b" '\''{"version": "0.1.0", "path": "larger"}'\'''
for std_name in access alloc core global heap os std; do
  refuses "has the name of a crate in Rattle's standard library" "rename $std_name"
  refuses "has the name of a crate in Rattle's standard library" "package crates '{\"larger\": {\"path\": \".\"}, \"$std_name\": {\"path\": \".\"}}'"
done
# Optional library crates (`arena`, `bump`, `gpu`, `half`) stay free to use as
# package/crate names, and packages can still depend on `//library/*` crates.
for opt_name in arena bump gpu half; do
  again
  rename "$opt_name"
  package name "\"$opt_name\""
  package crates "{\"$opt_name\": {\"path\": \".\", \"deps\": [\"std\"]}}"
  takes "@$opt_name//$opt_name:$opt_name" bazel query "@$opt_name//..."
done
# When an external package crate (`arena`) and `@rattle//library/arena` meet in
# the same program, `rules.bzl` stops analysis and names both targets (#706).
again
rename arena
package name '"arena"'
package crates '{"arena": {"path": ".", "deps": ["std"]}}'
sed -i 's|"@larger//larger"|"@arena//arena"|; /"@larger\/\/larger_again"/d' BUILD.bazel
bazel build --nobuild :program 2> "$work/errors" || { echo 'should analyze :program with @arena//arena'; tail -20 "$work/errors"; failed=1; }
sed -i 's|"@rattle//library/std",|"@rattle//library/std", "@rattle//library/arena",|' BUILD.bazel
! bazel build --nobuild :program > "$work/out" 2> "$work/errors" && grep -qF 'are both crates named `arena`, so rename one' "$work/errors" ||
  { echo 'should refuse @arena//arena alongside @rattle//library/arena'; cat "$work/out"; grep -E '^ERROR|Error in' "$work/errors" || true; failed=1; }
again
crate deps '["std", "arena"]'
takes '  deps = ["@rattle//library/core:core", "@rattle//library/std:std", "@rattle//library/arena:arena"],' \
  bazel query --output=build @larger//larger
refuses 'has the name of a device of Windows' 'rename con'
refuses 'so use `crates.from_file` once' 'echo '\''crates.from_file(file = "//:Rattle.json")'\'' >> MODULE.bazel'
refuses 'the module `other` uses cargo rattle' 'mkdir other
  sed "s/^\"\"\".*/module(name = \"other\")/; /^use_repo/d" MODULE.bazel > other/MODULE.bazel
  cp BUILD.bazel Rattle.json other
  printf "bazel_dep(name = \"other\")\nlocal_path_override(module_name = \"other\", path = \"other\")\n" >> MODULE.bazel'

# Project addresses (`from`, rfcs/0000-packages.md). The shared list of valid and invalid string
# addresses is addresses.json beside this script, which .github/scripts/test_crate_index.py and
# stack/cargo-rattle/tests/test_rfc723_requires_from.py read too, so the three address validators
# (crates.bzl, crate_index.py, cargo-rattle) cannot drift apart.
# Write the lists to files under $work first (not process substitution) so any Python or JSON
# error stops the script under `set -e` instead of silently running zero iterations.
python3 -c 'import json, sys; print("\n".join(json.load(open(sys.argv[1], encoding="utf-8"))["valid"]))' "$here/addresses.json" > "$work/valid_addresses"
python3 -c 'import json, sys; [print(json.dumps(it["address"]) + "\t" + it["refusal"]) for it in json.load(open(sys.argv[1], encoding="utf-8"))["invalid"]]' "$here/addresses.json" > "$work/invalid_addresses"
[ -s "$work/valid_addresses" ] && [ -s "$work/invalid_addresses" ]
while IFS= read -r addr; do
  again
  program from "\"$addr\""
  takes '@larger//larger:larger' bazel query @larger//...
done < "$work/valid_addresses"
# One line per vector: the address as a JSON string literal (quotes included) and the fixed text
# the error has to contain.
while IFS=$'\t' read -r json_addr refusal; do
  refuses "$refusal" "program from '$json_addr'"
done < "$work/invalid_addresses"

# A valid `from` does not change the generated targets, and never reaches the lock file.
again
program from '"github.com/someone/larger"'
takes '@larger//larger:larger' bazel query @larger//...
bazel query --output=build @larger//... > "$work/from.build" 2> /dev/null
cmp -s "$work/folder.build" "$work/from.build" || { echo '`from` should not change generated targets'; diff "$work/folder.build" "$work/from.build" || true; failed=1; }

again
by_url
program from '"example.org/seeds/larger_v1~a.b"'
takes '@larger//larger:larger' bazel query @larger//...
! grep -qF 'example.org/seeds/larger_v1~a.b' MODULE.bazel.lock || { echo 'the lock file should not have `from`'; failed=1; }

# The types around `from`: it has to be text, not a number or a boolean. addresses.json holds strings only.
refuses 'unknown key `from`' 'package from '\''"github.com/someone/larger"'\'''
refuses 'non-empty package address' 'program from 1'
refuses 'non-empty package address' 'program from 1.5'
refuses 'non-empty package address' 'program from true'
refuses 'non-empty package address' 'program from false'

[ "$failed" = 0 ]
echo "cargo rattle takes the package, and refused $refused others."
