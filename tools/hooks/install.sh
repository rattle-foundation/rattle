#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# Copies the hooks of this folder into .git/hooks. Run it on main, and again when a hook says that it is old.
#
# Do not point core.hooksPath at this folder: Git would then run whatever hook the checked-out branch has here, and
# that is code of whoever wrote the branch. This takes that setting back if an earlier version of the docs gave it to you.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
top=$(git -C "$here" rev-parse --show-toplevel)
cd "$top"
# What this folder holds has to be what main holds: a branch of somebody else would otherwise get its hooks copied.
if ! git diff --quiet origin/main -- "$here" 2>/dev/null; then
  echo "install.sh: tools/hooks differs from origin/main, so nothing was copied; run it on main" >&2; exit 1
fi
# Where Git looks now, whatever the setting is called and wherever it is written.
now() { cd "$(git rev-parse --git-path hooks)" 2>/dev/null && pwd -P; }
# Whether a folder is in what is checked out, here or in another worktree of this clone.
tree_of() { git -C "$1" rev-parse --is-inside-work-tree --path-format=absolute --git-common-dir 2>/dev/null; }
in_tree() { [ -n "$1" ] && [ "$(tree_of "$1")" = "$(tree_of "$here")" ]; }
to=$(git rev-parse --path-format=absolute --git-common-dir)/hooks
if [ -L "$to" ]; then
  echo "install.sh: $to is a link, so nothing was changed. Remove it, and run this again" >&2; exit 1
fi
mkdir -p "$to"
if in_tree "$(now)"; then
  git config --local --unset-all core.hooksPath || true
  # It is still there if the setting is yours for every repository: then this clone gets its own.
  if in_tree "$(now)"; then git config --local core.hooksPath "$to"; fi
  # And still, if it is this worktree's own, or is in a file that the settings include.
  if [ "$(now)" != "$(cd "$to" && pwd -P)" ]; then
    echo "install.sh: Git STILL takes its hooks from the checked-out tree, so any branch that you look at can run code here. Take out this setting, and run this again:" >&2
    git config --show-origin --get-all core.hooksPath >&2 || true
    exit 1
  fi
  echo "install.sh: Git no longer takes its hooks from tools/hooks"
elif [ "$(now)" != "$(cd "$to" && pwd -P)" ]; then
  echo "install.sh: core.hooksPath names another folder, $(now), so nothing was changed" >&2; exit 1
fi
cd "$here"
for hook in pre-commit pre-push; do
  if [ -e "$to/$hook" ] && ! grep -q MISTAKES.yaml "$to/$hook"; then
    echo "install.sh: $to/$hook is not one of ours, so it stays" >&2; exit 1
  fi
done
for hook in pre-commit pre-push; do install -m 755 "$hook" "$to/$hook"; done
echo "install.sh: pre-commit and pre-push are in $to"
