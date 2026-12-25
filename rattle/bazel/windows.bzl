# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""An executable for Windows, to lie beside a verdict.

No theorem covers it. The verdict is about the program's MIR, and the compiler that proves can't link for Windows:
that linker has no proofs, so it is a program of its own (`//compiler/cli/link_windows`).
"""

load(":limits.bzl", "LIMIT_ATTRIBUTES", "is_for_windows")
load(":malloc.bzl", "MALLOC_TUNING")
load(":rules.bzl", "CrateInfo")

# The linker runs here, so it is built for Linux whatever the program is for.
_for_this_machine = transition(
    implementation = lambda settings, attr: {"//bazel:target": "x86_64-linux"},
    inputs = [],
    outputs = ["//bazel:target"],
)

def _windows_executable_impl(ctx):
    if not is_for_windows(ctx):
        fail("%s needs `--//bazel:target=x86_64-windows`" % ctx.label)
    # PROGRAM.crate is the crate `PROGRAM`.
    name = ctx.attr.crate.label.name.partition(".")[0]
    objects, output = ctx.attr.crate[CrateInfo].unoptimized_objects, ctx.actions.declare_file(ctx.label.name + ".exe")
    ctx.actions.run(
        executable = ctx.executable._link_windows,
        arguments = [
            ctx.actions.args()
                .add_all(["link", "--unproved", "--target", "x86_64-windows", "--crate-name", name, "--output", output])
                .add_all(objects),
        ],
        inputs = objects,
        outputs = [output],
        env = MALLOC_TUNING,
        mnemonic = "RattleLinkWindows",
        progress_message = "Linking %{label} for Windows, with no proof",
    )
    return [DefaultInfo(files = depset([output, ctx.file.verdict]))]

windows_executable = rule(
    doc = "Links the crate's code as NAME.exe, and gives it with the program's verdict, which doesn't cover it.",
    implementation = _windows_executable_impl,
    attrs = LIMIT_ATTRIBUTES | {
        "crate": attr.label(doc = "The program's crate, PROGRAM.crate.", mandatory = True, providers = [CrateInfo]),
        "verdict": attr.label(doc = "The program, whose build gives its verdict.", allow_single_file = [".verdict"], mandatory = True),
        "_link_windows": attr.label(default = "//compiler/cli/link_windows", executable = True, cfg = _for_this_machine),
    },
)
