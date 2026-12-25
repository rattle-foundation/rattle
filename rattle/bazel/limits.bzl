# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""What a build picks for all of its crates, as in `--//bazel:max_type_depth=256`."""

_LimitInfo = provider(doc = "A limit's words for the command line.", fields = ["words"])

def _limit_impl(ctx):
    value = ctx.build_setting_value
    if value and not value.isdigit():
        fail("%s has to be a number" % ctx.label)
    return _LimitInfo(words = ["--" + ctx.label.name.replace("_", "-"), value] if value else [])

limit = rule(
    doc = "An empty value means the compiler's default. It is a string, since an int flag has only 31 bits.",
    implementation = _limit_impl,
    build_setting = config.string(flag = True),
)

# Each is the compiler's option of that name.
LIMITS = [
    "max_constant_steps",
    "max_copied_static_bytes",
    "max_expanded_bytes",
    "max_foreign_types",
    "max_guarded_alternatives",
    "max_implied_bounds",
    "max_interpreted_block_bytes",
    "max_interpreted_call_depth",
    "max_interpreted_elements",
    "max_interpreted_steps",
    "max_macro_depth",
    "max_macro_steps",
    "max_nested_screenings",
    "max_nested_solvers",
    "max_type_depth",
    "search_depth",
]

_TargetInfo = provider(doc = "What a build is for.", fields = ["is_windows"])

def _target_impl(ctx):
    value = ctx.build_setting_value
    if value not in ["x86_64-linux", "x86_64-windows"]:
        fail("%s has to be x86_64-linux or x86_64-windows" % ctx.label)
    return _TargetInfo(is_windows = value == "x86_64-windows")

target = rule(
    doc = "What every crate of the build is for. For Windows a proved program gets a verdict about its MIR, and no executable.",
    implementation = _target_impl,
    build_setting = config.string(flag = True),
)

LIMIT_ATTRIBUTES = {
    "_limits": attr.label_list(default = ["//bazel:" + name for name in LIMITS]),
    "_target": attr.label(default = "//bazel:target"),
}

def is_for_windows(ctx):
    return ctx.attr._target[_TargetInfo].is_windows

def target_words(ctx):
    """Nothing for Linux, so that its builds are what they were."""
    return ["--target", "x86_64-windows"] if is_for_windows(ctx) else []

def limit_words(ctx, max_type_depth = -1):
    """A `max_type_depth` that isn't negative takes the place of the build's."""
    if max_type_depth < 0:
        return [word for it in ctx.attr._limits for word in it[_LimitInfo].words]
    others = [it for it in ctx.attr._limits if it.label.name != "max_type_depth"]
    return [word for it in others for word in it[_LimitInfo].words] + ["--max-type-depth", str(max_type_depth)]
