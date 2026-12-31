#!/usr/bin/env python3
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Estimate unchanged inputs of a full check after each merge. Never selects CI work.

    python3 tools/ci/proof_reuse.py --ref main --merges 50 [--json]

Uses Git objects, not the checkout. See antt/docs/remote-cache-threat-model.md
for the unit, the limits of static analysis and why a match grants no trust.
"""
import argparse
import ast
import fnmatch
import io
import json
import posixpath
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "proofs"))
import plan  # noqa: E402
import reach  # noqa: E402
import remote  # noqa: E402


def git(root, *args, data=None):
    return subprocess.run(["git", *args], cwd=root, input=data, stdout=subprocess.PIPE, check=True).stdout


def snapshot(root, rev, blobs):
    """Batch the missing BUILD files and manifests. Read no historical code as a program."""
    files, wanted, links = set(), {}, {}
    for entry in git(root, "ls-tree", "-rz", rev).split(b"\0")[:-1]:
        header, raw = entry.split(b"\t", 1)
        path = raw.decode("utf-8", "surrogateescape")
        files.add(path)
        if header.startswith(b"120000 "):
            links[path] = header.split()[2]
        if (path.endswith(("/BUILD", "/BUILD.bazel")) or path in ("stack/test.sh", ".github/workflows/ci.yml")
                or path.startswith("antt/") and path.endswith("/Cargo.toml")):
            wanted[path] = header.split()[2]
    missing = (set(wanted.values()) | set(links.values())) - blobs.keys()
    if missing:
        stream = io.BytesIO(git(root, "cat-file", "--batch", data=b"".join(h + b"\n" for h in missing)))
        for _ in missing:
            oid, kind, size = stream.readline().split()
            if kind != b"blob":
                raise ValueError("expected a build file")
            blobs[oid] = stream.read(int(size)).decode("utf-8")
            stream.readline()
    # A link target is a path, even if its blob also appears as a text file.
    targets = {p: posixpath.normpath(posixpath.join(posixpath.dirname(p), blobs[h])) for p, h in links.items()}
    texts = {p: blobs[h].replace("\r\n", "\n") for p, h in wanted.items()}
    return files, texts, targets


def linked_inputs(paths, links):
    """Attribute an edit of a file or subtree to links which read it as well."""
    parents = set()
    for path in paths:
        while path:
            parents.add(path)
            path = posixpath.dirname(path)
    for path in links:
        steps = set()
        plan.unread.Tree._resolve(path, links, steps=steps)
        if steps & parents:
            yield path


def crate_graph(texts):
    """AnTT's workspace members and their inline path dependencies, including dev and target tables."""
    members = re.search(r'(?m)^members\s*=\s*(\[[^]]*\])', texts["antt/Cargo.toml"])
    patterns = ast.literal_eval(members[1])
    manifests = {posixpath.dirname(p): text for p, text in texts.items()
                 if p.startswith("antt/") and p.endswith("/Cargo.toml")}
    todo = [d for d in manifests if any(d.count("/") == pat.count("/") + 1 and fnmatch.fnmatchcase(d, "antt/" + pat)
                                       for pat in patterns)]
    # Cargo also includes in-tree path dependencies (e.g. kernels/proved/kernel).
    deps = {}
    while todo:
        d = todo.pop()
        if d not in deps:
            paths = re.findall(r'(?m)^[\w-]+\s*=\s*\{[^}\n]*\bpath\s*=\s*"([^"]+)"', manifests[d])
            deps[d] = {posixpath.normpath(posixpath.join(d, p)) for p in paths}
            todo.extend(deps[d])
    names = {d: re.search(r'(?m)^name\s*=\s*"([^"]+)"', manifests[d])[1] for d in deps}
    return {names[d]: (d, {names[p] for p in paths}) for d, paths in deps.items()}


def glob_files(node, files):
    """The test loops use simple file names or **/NAME and an optional exclude list."""
    def matches(path, pattern):
        if pattern.startswith("**/"):
            return fnmatch.fnmatchcase(posixpath.basename(path), pattern[3:])
        if "/" in pattern:
            raise ValueError(f"unsupported test glob {pattern}")
        return "/" not in path and fnmatch.fnmatchcase(path, pattern)
    include = ast.literal_eval(node.args[0])
    exclude = next((ast.literal_eval(k.value) for k in node.keywords if k.arg == "exclude"), [])
    return [p for p in files if any(matches(p, pat) for pat in include) and not any(matches(p, pat) for pat in exclude)]


def value(node, env, files):
    """Read only the BUILD expressions needed for loop lengths, tags and program variants."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.List):
        return [value(i, env, files) for i in node.elts]
    if isinstance(node, ast.Tuple):
        # Only literal columns affect test multiplicities. Leave expressions like stack sizes opaque.
        return tuple(i.value if isinstance(i, ast.Constant) else i for i in node.elts)
    if isinstance(node, ast.Dict):
        return {k.value: v for k, v in zip(node.keys, node.values)}
    if isinstance(node, ast.Subscript):
        return value(node.value, env, files)[node.slice.value]
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
        equal = value(node.left, env, files) == value(node.comparators[0], env, files)
        return equal == isinstance(node.ops[0], ast.Eq)
    if isinstance(node, ast.IfExp):
        return value(node.body if value(node.test, env, files) else node.orelse, env, files)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return value(node.left, env, files) + value(node.right, env, files)
    if isinstance(node, ast.ListComp):
        return [value(node.elt, row, files) for row in rows(node.generators, env, files)]
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id == "glob":
            return glob_files(node, files)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "items":
            return value(node.func.value, env, files).items()
    raise ValueError(f"unsupported test expression at line {node.lineno}")


def rows(generators, env, files):
    if not generators:
        yield env
        return
    g = generators[0]
    for item in value(g.iter, env, files):
        if isinstance(g.target, ast.Name):
            row = {**env, g.target.id: item}
        else:
            row = {**env, **{n.id: v for n, v in zip(g.target.elts, item, strict=True)}}
        if all(value(test, row, files) for test in g.ifs):
            yield from rows(generators[1:], row, files)


def test_count(node, env, files):
    """Count non-manual tests, including the variants in rattle/tests/defs.bzl."""
    if isinstance(node, ast.ListComp):
        return sum(test_count(node.elt, row, files) for row in rows(node.generators, env, files))
    if isinstance(node, ast.List):
        return sum(test_count(i, env, files) for i in node.elts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return test_count(node.left, env, files) + test_count(node.right, env, files)
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return 0
    kind = node.func.id
    if not kind.endswith("_test") and kind != "antt_library":
        return 0
    args = {k.arg: k.value for k in node.keywords}

    def option(key, default=False):
        return value(args[key], env, files) if key in args else default

    if "manual" in option("tags", []):
        return 0
    if kind != "program_test":
        return 1
    runs = 1 + (not option("o3") and not option("baseline")) + 2 * option("optimize_too")
    if option("loopback") or "processor" in args:
        runs = 0
    return runs + int(option("interpret", True) and not option("input"))


def call_name(node):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id
    return None


@lru_cache(maxsize=8192)
def package(text, files, stack):
    tree = ast.parse(text)
    # A load names the rule, not the package's data. Every .bzl edit is global below.
    labels = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Expr) and call_name(stmt.value) == "load":
            continue
        labels.update(n.value for n in ast.walk(stmt) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                      and n.value.startswith(("//", "@rattle//")))
    tests, proofs, env, direct = 0, [], {}, set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, (ast.Dict, ast.List, ast.BinOp)):
            if isinstance(stmt.value, ast.BinOp) and not isinstance(stmt.value.left, ast.ListComp):
                continue
            env[stmt.targets[0].id] = value(stmt.value, env, files)
        if not isinstance(stmt, ast.Expr):
            continue
        n = stmt.value
        kind = call_name(n)
        if stack:
            if kind and kind != "load":
                proofs.append(":local")
        elif kind in ("test_suite", "filegroup"):
            args = {k.arg: k.value for k in n.keywords}
            if kind == "test_suite" and ast.literal_eval(args["name"]) == "proved":
                proofs.extend(ast.literal_eval(args["tests"]))
            if kind == "filegroup" and ast.literal_eval(args["name"]) == "verdicts":
                proofs.append(":verdicts")
        elif any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                 and (c.func.id.endswith("_test") or c.func.id == "antt_library") for c in ast.walk(n)):
            count = test_count(n, env, files)
            tests += count
            if count and isinstance(n, ast.Call):
                name = next(k.value for k in n.keywords if k.arg == "name")
                if isinstance(name, ast.Constant):
                    direct.add(name.value)
    return labels, tests, proofs, direct


def bazel(files, texts):
    """Package graph from literal labels. Group targets by package, keeping the number in each."""
    workspaces = reach.workspaces(files)
    builds = {posixpath.dirname(p): t for p, t in texts.items() if p.endswith(("/BUILD", "/BUILD.bazel"))}
    sources = defaultdict(list)
    for p in files:
        if p.endswith((".rs", ".rt")):
            d = posixpath.dirname(p)
            while d and d not in builds:
                d = posixpath.dirname(d)
            if d:
                sources[d].append(p[len(d) + 1:])
    graph, tests, proofs, direct = {}, Counter(), Counter(), {}
    suite = set()
    for d, text in builds.items():
        ws = reach.deepest_workspace(d + "/", workspaces)
        if not ws:
            continue
        labels, count, targets, direct[d] = package(text, tuple(sorted(sources[d])), ws != "rattle")
        graph[d] = (d, set())
        for label in labels:
            repo, name = label.split("//", 1)
            dep = "rattle" if repo else ws
            pkg = name.split(":")[0]
            if "%" in pkg:
                prefix = dep + "/" + pkg.split("%")[0]
                graph[d][1].update(p for p in builds if p.startswith(prefix))
            else:
                graph[d][1].add(dep + "/" + pkg if pkg else dep)
        if count:
            tests[d] = count
        for target in targets:
            owner = d if target.startswith(":") else ws + "/" + target[2:].split(":")[0]
            if owner not in builds:
                raise ValueError(f"no package for {target}")
            proofs[owner] += 1
            if ws == "rattle":
                suite.add((owner, target.split(":")[-1]))
    # bazel_select puts members of //compiler:proved in proofs even when also non-manual.
    for owner, name in suite:
        if name in direct[owner]:
            tests[owner] -= 1
    return graph, tests, proofs


def category(paths):
    # A mixed merge is counted once, under the first matching cause.
    for name, prefixes in [
        ("antt-checker", ("antt/crates/", "antt/kernels/")),
        ("stdlib", ("antt/lib/", "rattle/library/")),
        ("compiler", ("rattle/compiler/", "rattle/bootstrap", "rattle/bazel/", "x86-model/")),
        ("ci", (".github/workflows/ci.yml", ".github/actions/", "tools/ci/")),
    ]:
        if any(p.startswith(prefixes) for p in paths):
            return name
    if not paths:
        return "empty"
    if all(p.startswith(("docs/", "tools/", ".github/")) or p.endswith(".md") for p in paths):
        return "docs/tools"
    if all(p.startswith(("stack/", "rattle/benchmarks/")) for p in paths):
        return "stack/benchmark"
    return "other"


def compare(files, texts, paths, links=None):
    """A miss in a package or crate propagates to every reverse dependency."""
    cause = category(paths)
    paths = set(paths) | set(linked_inputs(paths, links or {}))
    graph, tests, proofs = bazel(files, texts)
    crates = crate_graph(texts) if "antt/Cargo.toml" in texts else {}
    stack = plan.stack_scope.crates(texts["stack/test.sh"]) if "stack/test.sh" in texts else {}
    # Count each input directory of the release checker once, not its warm rerun or a planted failure.
    workflow = texts.get(".github/workflows/ci.yml", "")
    checks = set(re.findall(r'\./target/release/antt check (?:--no-cache )?([.\w/-]+)', workflow))
    common = any(p.startswith((".github/actions/", ".github/workflows/ci.yml", "tools/ci/plan.py", "tools/ci/steps.py"))
                 for p in paths)
    selected = reach.make_plan(paths, files, lambda d: d in graph)
    dirty = {ws + "/" + pkg if pkg else ws for ws, pkgs in selected.packages.items() for pkg in pkgs}
    dirty.update(d for d in graph if any(d == w or d.startswith(w + "/") for w in selected.full))
    # Roundtrip reads the checkout, including files outside every declared dependency.
    if any(p.startswith("rattle/") and p.endswith((".rt", ".rs")) for p in paths):
        dirty.update("rattle/" + label[2:].split(":")[0] for label in remote.NEEDS_TREE)
    # A removed package has no edges in this snapshot. A new one can
    # take files out of a parent glob, so include the enclosing package too.
    for path in paths:
        if path.endswith(("/BUILD", "/BUILD.bazel")):
            parent = posixpath.dirname(posixpath.dirname(path))
            while parent and parent not in graph:
                parent = posixpath.dirname(parent)
            if parent:
                dirty.add(parent)
    global_build = common or any(
        plan.compiler.is_input(p) or p.endswith(".bzl") or p in ("tools/ci/compiler.json", "tools/ci/bazel_select.py")
        or (p.endswith(("/BUILD", "/BUILD.bazel", "/MODULE.bazel")) and p not in files) for p in paths
    )
    missed = set(graph) if global_build else plan.affected_crates(dirty, graph)

    changed = {p for p in paths if p.startswith("antt/") and not plan.ANTT_DOCS.match(p)}
    owners = {plan.crate_of(p, crates) for p in changed}
    # project_yaml.rs compares the CLI's embedded files with the repository templates.
    if "antt-cli" in crates and any(p.startswith("docs/templates/project-yaml/") for p in paths):
        owners.add("antt-cli")
    if any(p.endswith("/Cargo.toml") for p in changed):
        owners.add(None)
    affected = set(crates) if common or None in owners else plan.affected_crates(owners, crates)
    # Attribute the example grammar to its readers (heads.py and specs.py)
    # before walking reverse dependencies. Leave the CI planner untouched.
    stack_inputs = paths
    if "http" in stack and any(p.startswith("rattle/examples/http/grammar/") for p in paths):
        stack_inputs = paths | {"stack/http/heads.py"}
    stack_dirty = plan.stack_scope.scope(stack_inputs, stack)
    check_all = common or changed or any(plan.ANTT_MOUNTS.match(p) or plan.ANTT_POSTGRES.match(p)
                                         or plan.ANTT_SPEC_CHECKS.match(p) for p in paths)
    groups = {}

    def record(name, total, misses, broad):
        groups[name] = {"units": total, "reused": total - misses, "coarse": 0 if broad else total - misses}

    workspace_edit = any(reach.deepest_workspace(p, selected.workspaces) for p in paths)
    for kind, counts in (("bazel_tests", tests), ("bazel_proofs", proofs)):
        record(kind, sum(counts.values()), sum(counts[d] for d in missed), workspace_edit)
    record("antt_crates", len(crates), len(affected), bool(changed))
    record("antt_checks", len(checks), len(checks) if check_all else 0, False)
    record("stack_crates", len(stack), len(stack) if common or stack_dirty is None else len(stack_dirty),
           any(p.startswith("stack/") for p in paths))
    total = {key: sum(g[key] for g in groups.values()) for key in ("units", "reused", "coarse")}
    if not total["units"]:
        raise ValueError("no units found")
    return {**total, "category": cause, "groups": groups}


def summary(rows):
    rates = [r["reused"] / r["units"] for r in rows]
    return {"merges": len(rows), "mean": statistics.mean(rates), "median": statistics.median(rates),
            "min": min(rates), "max": max(rates), "coarse_mean": statistics.mean(r["coarse"] / r["units"] for r in rows),
            **{key: sum(r[key] for r in rows) for key in ("units", "reused", "coarse")}}


def measure(root, ref, count):
    tip = git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    log = git(root, "log", "--first-parent", "--merges", f"-n{count}", "--format=%H %P", tip).decode().splitlines()
    if count < 1 or len(log) != count:
        raise ValueError(f"need {count} merges, found {len(log)} (check for shallow history)")
    rows, blobs = [], {}
    for line in log:
        rev, base, *_ = line.split()
        diff = git(root, "diff-tree", "-r", "--name-only", "--no-renames", "-z", base, rev)
        paths = diff.decode("utf-8", "surrogateescape").split("\0")[:-1]
        files, texts, links = snapshot(root, rev, blobs)
        row = compare(files, texts, paths, links)
        rows.append({"merge": rev, "parent": base, "paths": len(paths), **row})
    categories = {c: summary([r for r in rows if r["category"] == c]) for c in sorted({r["category"] for r in rows})}
    groups = {k: summary([r["groups"][k] for r in rows if r["groups"][k]["units"]])
              for k in sorted(rows[0]["groups"]) if any(r["groups"][k]["units"] for r in rows)}
    return {"tip": tip, "summary": summary(rows), "categories": categories, "groups": groups, "merges": rows}


def markdown(report):
    out = ["# Estimated reuse at `" + report["tip"] + "`", "",
           "Each merge against its first parent. Unit counts do not measure CPU time or actual hits.",
           "Coarse also drops the whole affected workspace group. Neither estimate authorizes skipping a check.", "",
           "| Group | Merges | Reused | Units | Mean | Median | Min | Max | Coarse mean |",
           "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, s in {"All": report["summary"], **report["categories"], **report["groups"]}.items():
        out.append(f"| {name} | {s['merges']} | {s['reused']} | {s['units']} | {s['mean']:.2%} | "
                   f"{s['median']:.2%} | {s['min']:.2%} | {s['max']:.2%} | {s['coarse_mean']:.2%} |")
    out += ["", "| Merge | Parent | Category | Paths | Reused | Units | Share | Coarse reused |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in report["merges"]:
        out.append(f"| {r['merge'][:12]} | {r['parent'][:12]} | {r['category']} | {r['paths']} | "
                   f"{r['reused']} | {r['units']} | {r['reused'] / r['units']:.2%} | {r['coarse']} |")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="main")
    parser.add_argument("--merges", type=int, default=50)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.merges < 1:
        parser.error("--merges must be positive")
    try:
        report = measure(Path.cwd(), args.ref, args.merges)
    except (ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, sort_keys=True) if args.json else markdown(report))


if __name__ == "__main__":
    main()
