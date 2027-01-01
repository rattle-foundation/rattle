#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Use the native xymoxy v0.1.3 seed once, then build hello with Foundation sources."""
import argparse
from pathlib import Path
import platform
import shutil
import struct
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_rattle as build  # noqa: E402

ROOT = build.REPO_DIR
SOURCE = build.RATTLE_DIR
STAGE = ROOT / "build/stage1"
TARGETS = b'#![targets("x86_64-linux", "x86_64-windows")]'


def check_binary(path):
    """Require a thin, signed ARM64 Mach-O executable."""
    with path.open("rb") as binary:
        header = binary.read(16)
    if len(header) != 16:
        raise ValueError(f"Truncated Mach-O header in {path}")
    magic, cpu, _, kind = struct.unpack("<IIII", header)
    if (magic, cpu, kind) != (0xFEEDFACF, 0x0100000C, 2):
        raise ValueError(f"Expected an ARM64 Mach-O executable at {path}")
    sp.run(["codesign", "--verify", "--strict", path], check=True, timeout=20)


def seed_root(crate, scratch):
    """Change only attributes the old parser rejects. Never edit symlink targets."""
    root = build.gs.crate_root(crate)
    core = crate == "library/core"
    if not core and TARGETS not in root.read_bytes():
        return root
    local = scratch / root.relative_to(SOURCE)
    # Some source files point outside their crate. Dereference them in the copy.
    shutil.copytree(root.parent, local.parent, symlinks=False)
    if core:
        for name, item in (("ffi/function.rt", "win64_fn"), ("cell.rt", "unsafe_cell_new"),
                           ("cell.rt", "unsafe_cell_raw_get")):
            path = local.parent / name
            marker = f'#[lang = "{item}"]'.encode()
            text = path.read_bytes()
            if text.count(marker) != 1:
                raise ValueError(f"Review the seed compatibility rule for {item} in {name}")
            path.write_bytes(text.replace(marker, b""))
    else:
        local.write_bytes(local.read_bytes().replace(TARGETS, b'#![targets("x86_64-linux")]'))
    return local


def bootstrap(seed, jobs, stage):
    check_binary(seed)
    with TemporaryDirectory(dir=stage) as tmp:
        folder = Path(tmp)
        units = build.compile_graph(seed, "compiler/cli/bootstrap", folder, jobs=jobs,
                                    source_root=lambda c: seed_root(c, folder / "sources"), target=None)
        binary = build.link_stage(seed, folder, units, "bootstrap", folder / "bootstrap")
        check_binary(binary)
        binary.replace(stage / "bootstrap")


def smoke(jobs, stage):
    compiler = stage / "bootstrap"
    check_binary(compiler)
    with TemporaryDirectory(dir=stage) as tmp:
        folder = Path(tmp)
        # The compatibility files have already been discarded. Compile the original library.
        units = build.compile_graph(compiler, "library/std", folder, jobs=jobs)
        source = SOURCE / "examples/hello-world-timing/rattle/src/main.rt"
        build.run_step(compiler, folder, "hello", "mir", ["--target", build.TARGET, str(source)],
                       ["library/core", "library/std"])
        binary = build.link_stage(compiler, folder, [*units, "hello"], "hello", folder / "hello")
        check_binary(binary)
        sp.run(["file", binary], check=True)
        result = sp.run([binary], capture_output=True, timeout=15, check=True)
        if result.stdout != b"Hello, world!\n" or result.stderr:
            raise RuntimeError(f"Unexpected output: {result.stdout!r} {result.stderr!r}")
        binary.replace(stage / "hello")
        print(result.stdout.decode(), end="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--seed", type=Path, help="path to a trusted, native xymoxy v0.1.3 compiler")
    inputs.add_argument("--smoke-only", action="store_true", help="test the existing build/stage1/bootstrap")
    parser.add_argument("-j", "--jobs", type=int, default=4)
    parser.add_argument("--stage-dir", type=Path, default=STAGE, help="output directory for bootstrap and hello")
    args = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine() != "arm64" or args.jobs < 1:
        sys.exit("Use a positive job count in a native Apple Silicon process.")
    stage = args.stage_dir.resolve()
    stage.mkdir(parents=True, exist_ok=True)
    if args.seed:
        bootstrap(args.seed.resolve(strict=True), args.jobs, stage)
    smoke(args.jobs, stage)


if __name__ == "__main__":
    main()
