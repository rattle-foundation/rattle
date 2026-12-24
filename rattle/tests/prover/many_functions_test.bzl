# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The checked inputs of the mixed arithmetic proof test."""

load("//bazel:logic.bzl", "LogicInfo")
load("//bazel:malloc.bzl", "MALLOC_TUNING")
load("//bazel:proofs.bzl", "ProofInfo")
load("//bazel:rules.bzl", "CrateInfo")

_LIBRARY = ["core", "os", "access", "global", "alloc", "heap", "std"]

def _quote(word):
    return "'" + word.replace("'", "'\"'\"'") + "'"

def _runfile(file):
    return "./" + file.short_path

def _many_functions_impl(ctx):
    core = ctx.attr._core[CrateInfo]
    std = ctx.attr._std[CrateInfo]
    proof = ctx.attr._std[ProofInfo]
    logic = ctx.attr._logic[LogicInfo]
    if sorted(proof.library.keys()) != sorted(_LIBRARY):
        fail("unexpected standard library for the mixed arithmetic proof")
    if logic.checked == None or not logic.roots:
        fail("the mixed arithmetic proof requires checked logic")

    compiler = ctx.executable.compiler
    program = ctx.executable.program
    generator = ctx.file.generator
    interfaces = [core.interface, std.interface, core.codegen_interface, std.codegen_interface]
    contracts = [proof.library[name].contracts for name in _LIBRARY]
    below = [proof.library[name].passed_on for name in _LIBRARY]
    args = [
        _runfile(compiler),
        _runfile(generator),
        _runfile(logic.hashes),
        _runfile(logic.checked),
    ] + [_runfile(file) for file in interfaces] + [
        MALLOC_TUNING["GLIBC_TUNABLES"],
    ] + [_runfile(file) for file in contracts] + ["--"]
    for name, root in logic.roots.items():
        args += ["--logic", name + "=" + _runfile(root).rpartition("/")[0]]

    script = ctx.actions.declare_file(ctx.label.name + ".sh")
    ctx.actions.write(
        script,
        "#!/bin/sh\nexec %s \"$TEST_TMPDIR\" %s\n" % (_quote(_runfile(program)), " ".join([_quote(word) for word in args])),
        is_executable = True,
    )
    return [DefaultInfo(
        executable = script,
        runfiles = ctx.runfiles(
            files = [compiler, program, generator, logic.hashes, logic.checked] + interfaces + contracts + below,
            transitive_files = depset(transitive = [logic.sources, proof.layouts]),
        ),
    )]

many_functions_test = rule(
    implementation = _many_functions_impl,
    test = True,
    attrs = {
        "compiler": attr.label(executable = True, cfg = "target", mandatory = True),
        "generator": attr.label(allow_single_file = [".py"], mandatory = True),
        "program": attr.label(allow_files = True, executable = True, cfg = "target", mandatory = True),
        "_core": attr.label(default = "//library/core:core", providers = [CrateInfo]),
        "_logic": attr.label(default = "//bazel:checked_logic", providers = [LogicInfo]),
        "_std": attr.label(default = "//library/std:std", providers = [CrateInfo, ProofInfo]),
    },
)
