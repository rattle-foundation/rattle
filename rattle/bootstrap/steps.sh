# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# The steps of ../bootstrap.sh. A crate is named by its Bazel label, without the leading slashes.
#
# Each compiler runs under $RUN_UNDER, if that is set. That has to let it write only to its stage's folder,
# and end all of its processes before it returns. So does the Cargo that compiles what stage 1 wrote for the image,
# whose folder is stage 2's. Such a command keeps from the compiler only the files that it can't read.

export LC_ALL=C PATH=$PWD/build/cargo/release:$PATH CARGO_TARGET_DIR=$PWD/build/cargo
RUSTFLAGS=$(grep -o -- '-C[^"]*' bazel/rust.bzl | xargs)
export RUSTFLAGS RUSTC_WRAPPER=$PWD/bootstrap/for-musl.sh
unset CARGO_ENCODED_RUSTFLAGS
# These would choose another antt, or other limits than the compiler's.
unset ANTT TIME MAX_TYPE_DEPTH SEARCH_DEPTH MAX_MACRO_DEPTH
musl=x86_64-unknown-linux-musl
# in the folder of a stage, since Cargo compiles here what a stage wrote
workspace=build/stage2/image-build
image=build/cargo/$musl/release/image
dev_image=build/cargo/$musl/dev-image/image

name() {
  echo "${1##*[/:]}"
}

# The file of a crate's root module. A generated one is under build/.
root() {
  ls "${1%:*}"/src/{lib,main}.rt "build/${1%:*}/src/lib.rt" 2> /dev/null || true
}

# Prefix shared by the single-file reader and the graph walker.
crate_dep_prefix='^ *(deps = \[)?"//'

# TARGET=x86_64-windows (windows.sh) adds what a crate lists in `windows.deps` beside its BUILD.bazel: one crate a line.
# Bazel does not read the file, and a Linux build never sets TARGET.
dependencies() {
  [ "$1" = library/core ] || echo library/core
  sed -En "s|${crate_dep_prefix}([^\"]*).*|\\2|p" "${1%:*}/BUILD.bazel"
  if [ "${TARGET:-}" = x86_64-windows ] && [ -f "${1%:*}/windows.deps" ]; then cat "${1%:*}/windows.deps"; fi
}

# Lists a crate and all those below it, each after its dependencies.
# Read the build files within one awk process instead of forking once per edge list.
crates() {
  CRATE_DEP_PREFIX=$crate_dep_prefix CRATE_TARGET=${TARGET:-} awk -v root="$1" '
    # The same list as the shell function of this name (tools/ci/test_bootstrap_crates.py compares them).
    function dependencies(crate, edges,    folder, file, n, rc, line, words, count, i) {
      folder = crate
      sub(/:[^:]*$/, "", folder)
      file = folder "/BUILD.bazel"
      n = 0
      if (crate != "library/core") edges[++n] = "library/core"
      while ((rc = getline line < file) > 0) {
        if (sub(prefix, "", line)) {
          sub(/".*$/, "", line)
          if (line != "") edges[++n] = line
        }
      }
      close(file)
      if (rc < 0) print "cannot read " file > "/dev/stderr"
      if (windows) {
        file = folder "/windows.deps"
        # Split at blanks, as the shell does with what the function prints.
        while ((getline line < file) > 0) {
          count = split(line, words)
          for (i = 1; i <= count; i++) edges[++n] = words[i]
        }
        close(file)
      }
      return n
    }
    BEGIN {
      prefix = ENVIRON["CRATE_DEP_PREFIX"]
      windows = ENVIRON["CRATE_TARGET"] == "x86_64-windows"
      stack[top = 1] = root
      while (top) {
        node = stack[top]
        if (done[top--]) { print node; continue }
        if (node in seen) continue
        seen[node] = 1
        stack[++top] = node; done[top] = 1
        n = dependencies(node, edges)
        for (i = n; i; --i) { stack[++top] = edges[i]; done[top] = 0 }
      }
    }'
}

# Fails if Cargo has put into this lock file a crate from outside that antt's lacks.
require_same_crates() {
  awk 'NR == FNR { known[$0]; next } /^(source|checksum) / && !($0 in known) { print; found = 1 } END { exit found }' \
    ../antt/Cargo.lock "$1" >&2 || { echo "error: $1 has crates that antt's lock file lacks" >&2; exit 1; }
}

# build_antt PACKAGE OPTION... Cargo runs in antt's folder, which chooses the toolchain.
# Its copy of antt's lock file changes only in the allocator. Cargo hashes the path of a crate from
# outside the workspace into its symbols, so the allocator is reached through a link in antt's
# target/, which Git ignores. With for-musl.sh, the executable then does not depend on where the
# checkout, Cargo's home or the toolchain lies.
build_antt() {
  local antt
  antt=$(cd ../antt && pwd -P)
  install -D -m 644 ../antt/Cargo.lock build/cargo/antt/Cargo.lock
  mkdir -p "$antt/target"
  ln -sfn "$PWD/bootstrap/image/for-antt" "$antt/target/for-antt"
  env -C ../antt cargo build --release --package "$1" --target $musl "${@:2}" \
    --config "resolver.lockfile-path='$PWD/build/cargo/antt/Cargo.lock'" \
    --config "patch.crates-io.mimalloc.path='$antt/target/for-antt'"
  require_same_crates build/cargo/antt/Cargo.lock
  install -D build/cargo/$musl/release/"$1" build/cargo/release/"$1"
}

# Writes the three crates that are computed from other sources. Their build files do the same.
generate_sources() {
  mkdir -p build/compiler/{backend/abi/tables/listings,proving/logic-hashes,cli/source-hash}/src
  {
    cat compiler/backend/abi/tables/listings/line.rt
    antt nf --whole --no-cache compiler/backend/abi/tables/assembly/src/Print.antt text | tr -d '"'
  } > build/compiler/backend/abi/tables/listings/src/lib.rt
  hash_logic | compiler/proving/logic-hashes/quote.sh > build/compiler/proving/logic-hashes/src/lib.rt
  hash_compiler | compiler/cli/source-hash/quote.sh > build/compiler/cli/source-hash/src/lib.rt
}

# Every stage puts this hash in the files that it writes.
hash_compiler() {
  local crate folders=()
  for crate in $(crates compiler/cli/rattle | grep -v cli/source-hash); do
    folders+=("$(dirname "$(root "$crate")")")
  done
  bazel/hash_sources.sh $(find "${folders[@]}" -name '*.rt')
}

# The license header of a file of the model of x86, if it has one. The locks' sums leave it out, so it has only comments.
model_header() {
  awk '(NR == 1 && !/^-- Copyright /) || !/^--( [^\r]*)?$/ { exit }
    { header = header $0 "\n" }
    /^-- (SPDX-License-Identifier: |Modified by )/ { printf "%s", header; exit }' "${X86_MODEL:-../x86-model}/$1"
}

model_body() {
  tail -n +$(($(model_header "$1" | wc -l) + 1)) "${X86_MODEL:-../x86-model}/$1"
}

# write_call_table FOLDER. It has to write the same modules as logic/linux/table/call_table.bzl,
# so it keeps their license headers beside that folder, in HEADERS.
write_call_table() {
  local sum file module parent part
  while read -r sum file; do
    module=${file#*/*/*/}
    mkdir -p "$(dirname "$1/$module")"
    { echo "$module:"; model_header "$file"; echo; } >> "$1/../HEADERS"
    model_body "$file" > "$1/$module"
    echo "$sum  $1/$module" | sha256sum --check --status ||
      { echo "$file in the model of x86 differs from logic/linux/table/model.lock" >&2; exit 1; }
    sed -Ei 's/\bX86(User)?\.([A-Z])/RattleCallTable.\2/g' "$1/$module"
  done < logic/linux/table/model.lock

  for module in $(cut -d / -f 4- logic/linux/table/model.lock); do
    parent=$1
    for part in $(tr / ' ' <<< "${module%.antt}"); do
      [ -e "$parent.antt" ] || grep -qsx "pub mod $part" "$parent/Lib.antt" || echo "pub mod $part" >> "$parent/Lib.antt"
      parent+=/$part
    done
  done
}

# Lists the libraries of //bazel:stated_logic with their hashes. It fails if it finds none.
hash_logic() {
  rm -rf build/call-table
  write_call_table build/call-table/src

  sed -En '/name = "(compiler|stated)_logic"/,/^\)/ s|.*"//(.*)": "(.*)",|\1 \2|p' bazel/BUILD.bazel | grep . |
    sed 's|^antt:std|antt/lib|; s|^antt:native|antt/lib/native|; s|^antt:reals|antt/lib/reals|; s|^antt:|antt/port/|' |
    sed 's|^logic/linux/table|build/call-table|' |
    while read -r folder library; do
      files=$(find -L "$folder/src" -name '*.antt' -printf '%P\n' | sort)
      bash bazel/hash_library.sh "$library" "$folder/src" $files
    done
}

# compile_with_antt OUTPUT. Each job takes up to 4 GiB.
compile_with_antt() {
  write_manifest $(crates compiler/cli/bootstrap) > "$1.crates"
  JOBS=${JOBS:-$(jobs_that_fit)} WORK=$PWD/$1.work SKIPPED=$PWD/bootstrap/skipped UNCOMPILED=$PWD/bootstrap/uncompiled \
    reference/stage0/stage0.sh --unproved "$1.crates" "$1"
}

# write_manifest CRATE...: the lines that stage0.sh reads, for crates listed each after its dependencies.
write_manifest() {
  local crate dependency
  for crate; do
    echo "$(name "$crate") $PWD/$(root "$crate")" $(for dependency in $(dependencies "$crate"); do name "$dependency"; done)
  done
}

jobs_that_fit() {
  local fit
  fit=$(awk '/^MemAvailable/ { print ($2 < 4.3e6 ? 1 : int($2 / 4.3e6)) }' /proc/meminfo)
  echo $((fit < $(nproc) ? fit : $(nproc)))
}

# A compiler may be hostile, so a link or a folder that it left is never moved, copied or followed.
require_plain_files() {
  local file
  for file; do
    [ -f "$file" ] && [ ! -L "$file" ] || { echo "error: $file is not a plain file" >&2; exit 1; }
  done
}

# step COMPILER FOLDER CRATE STEP ARGUMENT..
step() {
  ${RUN_UNDER:-} "$1" "$4" --library-crates core,os,access,heap,global,alloc,std \
    --crate-name "$(name "$3")" --output "$2/$(name "$3").$4" "${@:5}"
}

# What `rattle --version` says. A build that is given neither says `unknown`. The commit is the checkout's, and a tree
# with changes that are not committed says so, since the commit would not name what was built.
if [ -z "${RATTLE_COMMIT:-}" ] && git rev-parse HEAD > /dev/null 2>&1; then
  RATTLE_COMMIT=$(git rev-parse HEAD)
  [ -z "$(git status --porcelain --untracked-files=no 2> /dev/null)" ] || RATTLE_COMMIT=$RATTLE_COMMIT-dirty
fi

# source_step COMPILER FOLDER CRATE STEP
source_step() {
  local dependency options=()
  if [ "$(name "$3")" = cli ]; then
    [ -z "${RATTLE_VERSION:-}" ] || options+=(--env "cli/RATTLE_VERSION=$RATTLE_VERSION")
    [ -z "${RATTLE_COMMIT:-}" ] || options+=(--env "cli/RATTLE_COMMIT=$RATTLE_COMMIT")
  fi
  for dependency in $(dependencies "$3"); do
    dependency=$2/$(name "$dependency")
    options+=(--interface "$dependency.interface" --codegen-interface "$dependency.codegen-interface")
  done
  [ "$4" != object ] || options+=(--baseline)
  step "$@" "${options[@]}" "$(root "$3")"
}

# compile COMPILER FOLDER CRATE [STEP]. Each crate waits only for the interfaces of those before it.
compile() {
  local crate job jobs=()
  for crate in $(crates "$3"); do
    echo "  $(name "$crate")"
    source_step "$1" "$2" "$crate" "${4:-object}" &
    jobs+=($!)
    source_step "$1" "$2" "$crate" interface &
    source_step "$1" "$2" "$crate" codegen-interface
    wait $!
  done
  for job in "${jobs[@]}"; do wait "$job"; done
}

# write_shims COMPILER FOLDER. Writes FOLDER/antt.shims, the Rust source that the image's functions come from.
# The interfaces of compiler/antt and of the crates below it have to be in FOLDER already.
write_shims() {
  source_step "$@" compiler/antt shims
}

# write_shims_alone COMPILER FOLDER. The same, for a host that has no stage 2 and only wants the shims, as a Windows
# build of the image does. It makes just those interfaces, which is a small part of what stage 2 makes.
write_shims_alone() {
  local crate
  for crate in $(crates compiler/antt); do
    source_step "$1" "$2" "$crate" interface &
    source_step "$1" "$2" "$crate" codegen-interface
    wait $!
  done
  write_shims "$@"
}

# compile_with_prover COMPILER FOLDER. It also writes the two files that the image needs.
compile_with_prover() {
  compile "$@" compiler/cli/rattle
  write_shims "$@"
  step "$@" rattle imports "$2"/*.object
}

# optimize COMPILER FOLDER [-O3]. It compiles the whole compiler, by default as a dev build.
optimize() {
  local crate job jobs=()
  compile "$1" "$2" compiler/cli/rattle bodies

  for crate in $(crates compiler/cli/rattle); do
    [ ${#jobs[@]} -lt "$(nproc)" ] || { wait "${jobs[0]}"; jobs=("${jobs[@]:1}"); }
    optimize_crate "$1" "$2" "$crate" "${@:3}" &
    jobs+=($!)
  done
  for job in "${jobs[@]}"; do wait "$job"; done
}

# optimize_crate COMPILER FOLDER CRATE [-O3]. A crate may inline any function below it.
optimize_crate() {
  local below inputs=() own=$2/${3##*[/:]}
  for below in $(crates "$3" | sed '$d'); do
    inputs+=("$2/${below##*[/:]}.bodies")
  done
  step "$1" "$2" "$3" object "${@:4}" "$own.bodies" "${inputs[@]}" 2>&1 | sed '/no theorem covers it/d' >&2
}

# Cargo hashes a crate's path into its symbols, and that path is relative only inside the workspace.
# So this links antt into one. The lock file gives it the same versions of crates as antt has.
lay_out_image() {
  mkdir -p $workspace
  install -m 644 bootstrap/image/{Cargo.toml,*.rs} ../antt/Cargo.lock $workspace
  ln -sfn ../../../../antt $workspace/antt
  ln -sfn ../../../compiler/antt-facade $workspace/facade
}

# From stage 2 on they share one image. So that everyone's is the same, it gets none of the caller's
# variables. Cargo still reads its configuration files.
# What it compiles is stage 1's, which may name any file, so Cargo runs under $RUN_UNDER and writes only
# below $workspace. A stage may have left a link there, so it starts from nothing.
#
# `build_image dev-image` makes $dev_image instead, for work on the compiler: it is built sooner and runs
# slower. The mark in it goes into every compiler that is linked with it, release.sh refuses that one, and
# bootstrap.sh never makes one.
build_image() {
  local profile=${1:-release} mark=() dest=$image
  case $profile in
    release) ;;
    dev-image) mark=(--cfg dev_image); dest=$dev_image ;;
    *) echo "error: there is no image $profile" >&2; return 1 ;;
  esac
  local built=$workspace/target/$musl/$profile/image
  rm -rf $workspace
  lay_out_image
  require_plain_files build/stage2/{antt.shims,rattle.imports}
  cp build/stage2/{antt.shims,rattle.imports} $workspace
  mkdir $workspace/tmp
  ${RUN_UNDER:-} env -i -C ../antt PATH="$PATH" HOME="$HOME" TMPDIR="$PWD/$workspace/tmp" ${CARGO_HOME:+"CARGO_HOME=$CARGO_HOME"} ${RUSTUP_HOME:+"RUSTUP_HOME=$RUSTUP_HOME"} \
    RUSTFLAGS="$RUSTFLAGS" RUSTC_WRAPPER="$RUSTC_WRAPPER" \
    cargo rustc --profile "$profile" --offline --target $musl --target-dir "$PWD/$workspace/target" \
    --manifest-path "$PWD/$workspace/Cargo.toml" --bin image -- -Lnative=. -Clink-arg=--build-id=sha1 "${mark[@]}"
  require_plain_files $workspace/Cargo.lock $built
  require_same_crates $workspace/Cargo.lock
  install -D $built $dest
}

# link COMPILER FOLDER NAME OPTION..
link() {
  step "$1" "$2" "$3" link --unproved "${@:4}" "$2"/*.object
  require_plain_files "$2/$3.link"
  mv --no-target-directory "$2/$3.link" "$2/$3"
  chmod +x "$2/$3"
}
