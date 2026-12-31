# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Tests of the compiler's crates."""

load("@rules_shell//shell:sh_test.bzl", "sh_test")
load("//bazel:rules.bzl", "rattle_binary", "rattle_library")

# What a program that runs in its source folder reads of the libraries: their own files (rattle/bazel/rules.bzl, `_export_files`).
_LIBRARY_FILES = ["//library/%s:%s_files" % (crate, crate) for crate in ["access", "alloc", "core", "global", "heap", "os", "std"]]

# And the programs that the compiler's tests read by path (compiler/driver/tests/programs/src/written.rt).
_CORPUS = ["//compiler/driver/tests/programs:corpus"]

def unit_tests(name, deps, cc_deps = None, **kwargs):
    """Builds the library NAME, whose tests src/main.rt lists. NAME_test runs them."""
    rattle_library(name = name, deps = deps, **kwargs)
    rattle_binary(
        name = name + "_main",
        cc_deps = cc_deps,
        deps = deps + [name, "//compiler/test-harness:test_harness"],
        **kwargs
    )
    sh_test(
        name = name + "_test",
        srcs = ["//compiler/test-harness:run.sh"],
        args = ["$(rootpath %s_main)" % name],
        data = [name + "_main"],
        tags = ["runs_program"],
    )

def printing_test(name, arguments = [], in_source = False, data = [], **kwargs):
    """Builds the program NAME. NAME_test checks that, given `arguments`, it prints the package's file stdout.

    With in_source it runs in the package's folder, and may read any source. So its result isn't cached. What it reads
    is data: the files of the package and those of the libraries, where a machine that only has the declared inputs
    (a sandbox, a remote executor) finds them. A program that reads another package's files says so in `data`.
    """
    rattle_binary(name = name, **kwargs)
    sh_test(
        name = name + "_test",
        size = "large",
        srcs = ["//compiler/test-harness:compare.sh"],
        args = ["$(rootpath %s)" % name, "$(rootpath stdout)", "in-source" if in_source else "here"] + arguments,
        data = [name, "stdout"] + data + (native.glob(["**"], exclude = ["BUILD.bazel", "stdout"], allow_empty = True) + _LIBRARY_FILES + _CORPUS if in_source else []),
        tags = ["runs_program"] + (["external"] if in_source else []),
    )
