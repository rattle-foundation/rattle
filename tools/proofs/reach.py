# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Which proof targets a change can reach: the part of tools/proofs that needs no Bazel and no container.

A *workspace* is a folder with a MODULE.bazel: `rattle/` and the folders of `stack/` that prove something
(`stack/http`, `stack/crypto`). A stack workspace uses `@rattle` (the folder `rattle/`), so a change under
`rattle/` can reach it too. For a changed path this module says which workspace and Bazel package it is in,
or why it is no input of any proof. Bazel itself (in the container) then turns packages into targets with
`rdeps`. A path that cannot be placed widens the plan, never narrows it.

Standard library only."""
import re

RATTLE = "rattle"

# Files that every rule of the workspace reads, or that change what Bazel loads.
WORKSPACE_FILES = ("MODULE.bazel", "MODULE.bazel.lock", ".bazelrc", ".bazelversion", "REPO.bazel", "user.bazelrc")
# Paths of rattle/ that every rule of every workspace reads.
RATTLE_GLOBAL = re.compile(r"^rattle/(bazel/|third_party/|bootstrap(\.sh|/)|antt/|BUILD\.bazel$)|\.bzl$")
# Outside rattle/: antt builds the checker that every proof runs, the models are read by a repository rule.
OUTSIDE_GLOBAL = re.compile(r"^(antt/|x86-model/)")
# Paths that no proof reads. The order matters: the first match wins.
INERT = re.compile(
    r"^(LICENSE|NOTICE|MAINTAINERS|CODE_OF_CONDUCT\.md|\.gitattributes|\.gitignore|\.github/|docs/|rfcs/|skills/|tools/|"
    r"antt/(docs|editors|bench)/|antt/[^/]*\.md$|rattle/(docs/|[^/]*\.md$|LICENSE|NOTICE)|[^/]*\.md$|stack/[^/]*\.(md|py|sh|ps1)$)")
ANTT_INERT = re.compile(r"^antt/(docs|editors|bench)/|^antt/[^/]*\.md$|^antt/LICENSE")


def workspaces(tree_paths):
    """The workspace folders of a tree, from its list of file paths: `rattle` first, then the stack ones sorted."""
    found = set()
    for p in tree_paths:
        if p.endswith("/MODULE.bazel"):
            d = p[: -len("/MODULE.bazel")]
            if d == RATTLE or d.startswith("stack/"):
                found.add(d)
    return sorted(found, key=lambda d: (d != RATTLE, d))


def deepest_workspace(path, wss):
    best = None
    for w in wss:
        if path.startswith(w + "/") and (best is None or len(w) > len(best)):
            best = w
    return best


def package_of(path, ws, has_build):
    """The nearest folder at or above `path`, inside `ws`, that has a BUILD file (`""` is the root package), or None.
    `has_build(dir)` says whether a folder (relative to the repository) has a BUILD.bazel or BUILD."""
    d = path.rsplit("/", 1)[0] if "/" in path else ""
    while True:
        if has_build(d):
            return d[len(ws) + 1:] if d != ws else ""
        if d == ws or d == "":
            return None
        d = d.rsplit("/", 1)[0] if "/" in d else ""


class Plan:
    """What the changed paths select.

    full[workspace] -> the reason that every target of the workspace is selected (a dict ws -> reason)
    packages[workspace] -> packages of that workspace that changed
    rattle_packages -> packages of rattle/ that changed (they reach the stack workspaces through @rattle)
    left_out -> [(path, reason)]: changed paths that are no input of a proof, said plainly
    """

    def __init__(self, wss):
        self.workspaces = list(wss)
        self.full = {}
        self.packages = {w: set() for w in wss}
        self.rattle_packages = set()
        self.left_out = []

    def widen(self, reason, which=None):
        for w in which or self.workspaces:
            self.full.setdefault(w, reason)

    def selects_anything(self):
        return bool(self.full or any(self.packages.values()) or self.rattle_packages)


def make_plan(changed, tree_paths, has_build, full_reason=None):
    """`changed`: paths from `git diff --name-only`. `tree_paths`: every path of the new tree (to find workspaces).
    `has_build(dir)`: does the folder have a BUILD file in the new tree."""
    wss = workspaces(tree_paths)
    plan = Plan(wss)
    if full_reason:
        plan.widen(full_reason)
    if not wss:
        plan.left_out.append(("(tree)", "no workspace (MODULE.bazel) found: nothing can be selected"))
        return plan
    for path in changed:
        if ANTT_INERT.match(path):
            plan.left_out.append((path, "documentation of antt: no proof reads it"))
        elif OUTSIDE_GLOBAL.match(path):
            plan.widen(f"{path.split('/')[0]}/ changed: every proof runs the checker built from it")
        elif RATTLE_GLOBAL.search(path):
            plan.widen(f"{path}: a file that every rule reads")
        elif INERT.match(path):
            plan.left_out.append((path, "no proof reads it"))
        else:
            ws = deepest_workspace(path, wss)
            if ws is None:
                plan.left_out.append((path, "in no Bazel workspace"))
                continue
            name = path[len(ws) + 1:]
            if "/" not in name and name in WORKSPACE_FILES:
                plan.widen(f"{path}: a file that every rule of {ws} reads", [ws] if ws != RATTLE else None)
                continue
            pkg = package_of(path, ws, has_build)
            if pkg is None:
                plan.left_out.append((path, f"in no Bazel package of {ws}"))
            elif not PLAIN_PACKAGE.fullmatch(pkg):
                plan.widen(f"{path!r}: a package whose name cannot be written in a query", [ws] if ws != RATTLE else None)
            elif ws == RATTLE:
                plan.rattle_packages.add(pkg)
                plan.packages[RATTLE].add(pkg)
            else:
                plan.packages[ws].add(pkg)
    return plan


# A package's folder as it can stand in a Bazel query word. Another name (a parenthesis, a space, a quote) would be read as
# part of the query and could take targets out of it, so it selects everything that it could reach instead.
PLAIN_PACKAGE = re.compile(r"[A-Za-z0-9_./~@-]*")


def label_set(ws, pkgs, via_rattle=False):
    """`//pkg:*` for each package (root package: `//:*`); `@rattle//pkg:*` when the packages are rattle's seen from a stack workspace."""
    prefix = "@rattle//" if via_rattle else "//"
    return [f"{prefix}{p}:*" for p in sorted(pkgs)]


# Everything a workspace can prove. rattle/: the tests that `bazel test //...` runs plus the manual ones of //compiler:proved
# (the compiler's own proofs). A stack workspace: every rule; the proofs run when a rattle_library is built.
ALL_RATTLE = '(tests(//...) except attr(tags, "\\bmanual\\b", //...)) union tests(//compiler:proved)'
ALL_STACK = "kind('rule', //...)"


def affected_rules(plan, ws):
    """The reverse dependencies before restricting the answer to tests or libraries."""
    if ws in plan.full:
        return "//..."
    sets = label_set(ws, plan.packages[ws])
    if ws != RATTLE and plan.rattle_packages:
        sets += label_set(ws, plan.rattle_packages, via_rattle=True)
    return f"rdeps(//..., set({' '.join(sets)}))" if sets else None


def selection_queries(plan, ws):
    """(reach, everything): two Bazel query expressions for a workspace. `reach` is None when no changed path reaches the
    workspace; it equals `everything` when the workspace is selected as a whole. The driver intersects `reach` with `everything`
    (a manual test that is not in //compiler:proved is not run)."""
    everything = ALL_RATTLE if ws == RATTLE else ALL_STACK
    reach = affected_rules(plan, ws)
    if reach is None:
        return None, everything
    if ws in plan.full:
        return everything, everything
    return (f"tests({reach})" if ws == RATTLE else f"kind('rule', {reach})"), everything


def built_not_tested(plan, ws):
    """Targets that are built, not tested, that the plan adds for a workspace: //compiler:verdicts (a filegroup of the
    compiler's results) when the compiler changed or the whole of rattle/ is selected."""
    if ws != RATTLE:
        return []
    if RATTLE in plan.full or any(p == "compiler" or p.startswith("compiler/") for p in plan.packages[RATTLE]):
        return ["//compiler:verdicts"]
    return []
