#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Native Apple Silicon macOS multi-stage builder for Rattle.

Orchestrates:
  - Fast parallel per-crate compilation (`interface`, `codegen-interface`, `mir`, `shims`)
  - Native `aarch64-apple-darwin` `libantt_facade.dylib` build with exported `rattle_shim_*`
  - Direct ARM64 Mach-O linking (`arm64-link`)
  - Full Stage 2 -> Stage 3 -> Stage 4 byte-for-byte fixed-point self-hosting
  - The same compiler at `-O3`, built by a finished one, as a step of its own
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import concurrent.futures
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

MACOS_DIR = Path(__file__).resolve().parent
RATTLE_DIR = MACOS_DIR.parents[1]
REPO_DIR = RATTLE_DIR.parent
sys.path.insert(0, str(MACOS_DIR))
import generate_sources as gs  # noqa: E402

LIBRARY_CRATES = "core,os,access,heap,global,alloc,std"
TARGET = "arm64-macos"
# The facade as the compiler's Mach-O names it: beside the compiler
FACADE = "@loader_path/libantt_facade.dylib"


def crate_name(crate: str) -> str:
    return re.split(r"[/:]", crate)[-1]


class OlderCompiler(RuntimeError):
    pass


def run_step(
    compiler: Path,
    out_dir: Path,
    crate: str,
    step: str,
    extra_args: list[str],
    deps: list[str] | None = None,
) -> Path:
    cname = crate_name(crate)
    out_file = out_dir / f"{cname}.{step}"
    cmd = [
        str(compiler),
        step,
        "--library-crates",
        LIBRARY_CRATES,
        "--crate-name",
        cname,
        "--output",
        str(out_file),
    ]
    if crate == "compiler/cli":
        cmd += ["--env", f"cli/RATTLE_HOST_TARGET={TARGET}"]
    if deps is not None:
        for d in deps:
            dn = crate_name(d)
            cmd += [
                "--interface",
                str(out_dir / f"{dn}.interface"),
                "--codegen-interface",
                str(out_dir / f"{dn}.rtc"),
            ]
    cmd += extra_args
    res = subprocess.run(cmd, cwd=RATTLE_DIR, capture_output=True, text=True)
    if res.returncode != 0:
        if "--target" in extra_args and "take an ARM64 `--target`" in res.stderr:
            raise OlderCompiler(
                f"{compiler} is from before this tree: its `{step}` takes no `--target {TARGET}`. "
                "`build-rattle` and `check-crate` build with it if you add `--older-compiler`."
            )
        raise RuntimeError(
            f"{step} failed for {crate} (rc={res.returncode}):\n"
            f"CMD: {' '.join(cmd)}\n"
            f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return out_file


def compile_graph(
    compiler: Path,
    target_crate: str,
    out_dir: Path,
    jobs: int = 8,
    skip_existing: bool = False,
    source_root: Callable[[str], Path] = gs.crate_root,
    target: str | None = TARGET,
) -> list[str]:
    """Compile interface, codegen-interface, and mir for `target_crate` and all its deps.

    `target` is None for a compiler that is older than this tree: it takes an ARM64 `--target` for no step that reads source.
    What it makes has x86-64 Linux's numbers in `std`, and only its error messages show them.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    crates = gs.all_crates(target_crate)
    dep_map = {c: gs.deps_of(c) for c in crates}
    root_map = {c: str(source_root(c)) for c in crates}
    flags = ["--target", target] if target else []

    # Build interfaces in topological waves (so every crate's deps finish before it starts)
    done_iface: set[str] = set()
    remaining = list(crates)
    t0 = time.monotonic()

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        mir_futures: dict[str, concurrent.futures.Future] = {}

        def compile_step(c: str, step: str, outputs: list[Path], options: list[str]) -> str:
            # A directory may contain a partial build, or crates from several check-crate runs.
            # Remember the target separately for each step and bind it to all of that step's outputs.
            stamp = outputs[0].with_name(outputs[0].name + ".target")

            def signature() -> bytes:
                hashes = [sha256_file(p) for p in outputs]
                return " ".join([*flags, *hashes]).encode()

            if skip_existing and stamp.is_file() and all(p.is_file() for p in outputs):
                if stamp.read_bytes() == signature():
                    return c
            stamp.unlink(missing_ok=True)
            run_step(compiler, out_dir, c, step, [*flags, *options, root_map[c]], dep_map[c])
            stamp.write_bytes(signature())
            return c

        def do_iface(c: str) -> str:
            cname = crate_name(c)
            iface = out_dir / f"{cname}.interface"
            ciface = out_dir / f"{cname}.rtc"
            return compile_step(c, "interface", [iface, ciface], ["--codegen-output", str(ciface)])

        def do_mir(c: str) -> str:
            return compile_step(c, "mir", [out_dir / f"{crate_name(c)}.mir"], [])

        wave = 0
        while remaining:
            ready = [c for c in remaining if all(d in done_iface for d in dep_map[c])]
            if not ready:
                raise RuntimeError(f"Dependency cycle in remaining crates: {remaining[:5]}")
            wave += 1
            print(
                f"[build] wave {wave}: {len(ready)} crate(s) ({', '.join(crate_name(c) for c in ready[:5])}{'...' if len(ready) > 5 else ''})",
                flush=True,
            )
            iface_futs = {ex.submit(do_iface, c): c for c in ready}
            for fut in concurrent.futures.as_completed(iface_futs):
                c = fut.result()
                done_iface.add(c)
                # As soon as interfaces are ready, kick off MIR generation in background!
                mir_futures[c] = ex.submit(do_mir, c)
            remaining = [c for c in remaining if c not in done_iface]

        # Wait for all MIR jobs
        mir_done = 0
        for fut in concurrent.futures.as_completed(mir_futures.values()):
            fut.result()
            mir_done += 1
            if mir_done % 25 == 0 or mir_done == len(crates):
                dt = time.monotonic() - t0
                print(f"[build] mir: {mir_done}/{len(crates)} ({dt:.1f}s)", flush=True)

    return crates


def facade_environment() -> dict[str, str]:
    """The environment of the facade build: the same bytes from a checkout in any folder.

    No flag may name a local folder: antt-elab's build script hashes RUSTFLAGS into its stamp. So `trim-paths` in the
    manifest maps the Cargo home. The linker's UUID hashes the install name, and the paths of the object files in the
    debug map unless -S leaves that out. The bytes still follow the toolchain, Xcode, and the caller's own RUSTFLAGS and
    Cargo configuration.
    """
    env = dict(os.environ)
    # rustc's default, macOS 11, is older than the 15 that the compiler itself is linked for.
    env.pop("MACOSX_DEPLOYMENT_TARGET", None)
    flag = "-Clink-arg=-Wl,-S,-install_name,@loader_path/libantt_facade.dylib"
    env.pop("CARGO_ENCODED_RUSTFLAGS", None)
    env["RUSTFLAGS"] = " ".join(filter(None, [env.get("RUSTFLAGS", ""), flag]))
    env["CARGO_INCREMENTAL"] = "0"
    return env


def write_facade_workspace(ws: Path, shims_file: Path) -> None:
    """Write the Cargo workspace of `libantt_facade.dylib` to `ws`."""
    facade_pkg = ws / "facade-pkg"
    ws.mkdir(parents=True, exist_ok=True)
    facade_pkg.mkdir(parents=True, exist_ok=True)

    # Symlink antt and compiler/antt-facade
    antt_link = ws / "antt"
    if antt_link.is_symlink() or antt_link.exists():
        antt_link.unlink()
    antt_link.symlink_to(REPO_DIR / "antt")

    facade_src_link = facade_pkg / "src"
    if facade_src_link.is_symlink() or facade_src_link.exists():
        facade_src_link.unlink()
    facade_src_link.symlink_to(RATTLE_DIR / "compiler" / "antt-facade" / "src")

    # antt's Cargo.lock pins the outside crates. Cargo adds these two packages to it, so not `--locked`.
    shutil.copy2(REPO_DIR / "antt" / "Cargo.lock", ws / "Cargo.lock")
    shutil.copy2(shims_file, ws / "antt.shims")

    # Inner rlib package: `antt-facade` (exposed as `::antt_facade::*` to `antt.shims`!)
    # Through the `antt` link of the workspace, so that the folder of the checkout is in no path of the build.
    antt_crates = "../antt/crates"
    (facade_pkg / "Cargo.toml").write_text(
        f"""[package]
name = "antt-facade"
version = "0.1.0"
edition = "2024"

[lib]
path = "src/lib.rs"

[dependencies]
antt-elab = {{ path = "{antt_crates}/antt-elab" }}
antt-lsp = {{ path = "{antt_crates}/antt-lsp" }}
antt-meter = {{ path = "{antt_crates}/antt-meter" }}
antt-native = {{ path = "{antt_crates}/antt-native" }}
antt-process-sys = {{ path = "{antt_crates}/antt-process-sys" }}
antt-terms = {{ path = "{antt_crates}/antt-terms" }}
antt-text = {{ path = "{antt_crates}/antt-text" }}
""",
        encoding="utf-8",
    )

    # Outer cdylib package: `antt-facade-dylib` exporting `libantt_facade.dylib`
    (ws / "Cargo.toml").write_text(
        # The linker leaves debug information out (-S), so rustc needn't strip. If that fails, rustc only warns.
        """cargo-features = ["trim-paths"]

[package]
name = "antt-facade-dylib"
version = "0.1.0"
edition = "2024"

[lib]
name = "antt_facade"
crate-type = ["cdylib"]
path = "lib.rs"

[dependencies]
antt-facade = { path = "facade-pkg" }

[workspace]
exclude = ["antt"]

[profile.release]
lto = "thin"
codegen-units = 4
debug = 0
strip = "none"
trim-paths = "all"
overflow-checks = true
package.antt-appendvec.debug-assertions = true
""",
        encoding="utf-8",
    )

    (ws / "lib.rs").write_text(
        """//! Native macOS Apple Silicon dynamic library exporting `antt-facade` + `rattle_shim_*`.

pub extern crate antt_facade;

#[path = "antt.shims"]
pub mod shims;
""",
        encoding="utf-8",
    )


def build_facade_dylib(shims_file: Path, out_dylib: Path) -> None:
    """Build native Apple Silicon `libantt_facade.dylib` exporting all `rattle_shim_*` symbols."""
    ws = REPO_DIR / "build" / "macos-facade-dylib"
    write_facade_workspace(ws, shims_file)
    compile_facade(ws, REPO_DIR / "build" / "cargo-macos-facade", out_dylib)


def compile_facade(ws: Path, target_dir: Path, out_dylib: Path) -> None:
    """Compile the workspace `ws`, sign the library and check what it exports."""
    print(f"[facade] building native Apple Silicon libantt_facade.dylib...", flush=True)
    cmd = [
        "cargo",
        "build",
        "--release",
        "--manifest-path",
        str(ws / "Cargo.toml"),
        "--target-dir",
        str(target_dir),
    ]
    res = subprocess.run(cmd, cwd=REPO_DIR / "antt", capture_output=True, text=True, env=facade_environment())
    if res.returncode != 0:
        raise RuntimeError(f"cargo build libantt_facade.dylib failed:\n{res.stdout}\n{res.stderr}")

    built = target_dir / "release" / "libantt_facade.dylib"
    out_dylib.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, out_dylib)

    # Set install name to @loader_path/libantt_facade.dylib and ad-hoc sign
    subprocess.run(
        ["install_name_tool", "-id", "@loader_path/libantt_facade.dylib", str(out_dylib)],
        check=True,
    )
    subprocess.run(["codesign", "-f", "-s", "-", "-i", "libantt_facade", str(out_dylib)], check=True, capture_output=True)

    # Verify exported rattle_shim_* symbols
    nm = subprocess.run(["nm", "-gU", str(out_dylib)], capture_output=True, text=True, check=True)
    shims = [l for l in nm.stdout.splitlines() if "_rattle_shim_" in l]
    print(
        f"[facade] built {out_dylib} ({out_dylib.stat().st_size:,} bytes, {len(shims)} exported rattle_shim_* symbols)",
        flush=True,
    )
    if not shims:
        raise RuntimeError("No _rattle_shim_* symbols exported from libantt_facade.dylib!")


def link_stage(
    compiler: Path,
    stage_dir: Path,
    crates: list[str],
    main_crate: str,
    out_bin: Path,
    foreign_dylib: str | None = None,
    target: str = TARGET,
) -> Path:
    mir_files = [str(stage_dir / f"{crate_name(c)}.mir") for c in crates]
    cmd = [
        str(compiler),
        "arm64-link",
        "--unproved",
        "--target",
        target,
        "--library-crates",
        LIBRARY_CRATES,
        "--crate-name",
        main_crate,
        "--output",
        str(out_bin),
    ]
    if foreign_dylib is not None:
        cmd += ["--image", foreign_dylib]
    cmd += mir_files
    t0 = time.monotonic()
    res = subprocess.run(cmd, cwd=RATTLE_DIR, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"arm64-link failed for {main_crate} (rc={res.returncode}):\n"
            f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    dt = time.monotonic() - t0
    print(f"[link] built {out_bin} ({out_bin.stat().st_size:,} bytes in {dt:.2f}s)", flush=True)
    return out_bin


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def build_rattle_stage(
    compiler: Path,
    stage_dir: Path,
    jobs: int,
    dylib_source: Path | None = None,
    skip_existing: bool = False,
    target: str | None = TARGET,
) -> tuple[Path, Path]:
    if dylib_source is not None and not dylib_source.is_file():
        sys.exit(f"there is no file {dylib_source} to take as libantt_facade.dylib")
    crates = compile_graph(compiler, "compiler/cli/rattle", stage_dir, jobs=jobs, skip_existing=skip_existing, target=target)

    # Generate antt.shims from compiler/antt
    antt_deps = gs.deps_of("compiler/antt")
    shims_file = run_step(
        compiler,
        stage_dir,
        "compiler/antt",
        "shims",
        [*(["--target", target] if target else []), str(gs.crate_root("compiler/antt"))],
        antt_deps,
    )
    print(f"[shims] generated {shims_file} ({shims_file.stat().st_size:,} bytes)", flush=True)

    stage_dylib = stage_dir / "libantt_facade.dylib"
    if dylib_source is not None:
        shutil.copy2(dylib_source, stage_dylib)
    else:
        build_facade_dylib(shims_file, stage_dylib)

    out_bin = stage_dir / "rattle"
    link_stage(
        compiler,
        stage_dir,
        crates,
        "rattle",
        out_bin,
        foreign_dylib=FACADE,
    )
    return out_bin, stage_dylib


def optimized_command(compiler: Path, out_bin: Path, threads: int, variables: list[str], target: str = TARGET) -> list[str]:
    """The one `build` that makes the whole compiler at -O3, which `arm64-link` can't.

    It differs from the steps of the other stages in two ways. `build` adds checks at run time to every crate that isn't
    the library's, and `--unchecked` takes them out again. And its `as` always keeps the low bits of a number that
    doesn't fit, where the steps rely on a proof that it does. `--no-fallback`: a compiler that the optimizer gave up on
    has to be an error here, not a note.
    """
    cmd = [str(compiler), "build", "--unproved", "--unchecked", "--target", target, "-O3", "--no-fallback"]
    cmd += ["--threads", str(threads), "--library-crates", LIBRARY_CRATES, "--crate-name", "rattle", "--image", FACADE]
    for variable in [f"RATTLE_HOST_TARGET={target}", *variables]:
        cmd += ["--env", f"cli/{variable}"]
    cmd += ["--output", str(out_bin)]
    for crate in gs.all_crates("compiler/cli/rattle"):
        # Relative to the folder that it runs in: `,` and `=` in the path of a checkout would mean something else here.
        root = gs.crate_root(crate).relative_to(RATTLE_DIR)
        cmd.append(",".join([f"{crate_name(crate)}={root}", *map(crate_name, gs.deps_of(crate))]))
    return cmd


def build_optimized(compiler: Path, out_dir: Path, threads: int, variables: list[str] | None = None) -> Path:
    """Have a finished compiler build OUT_DIR/rattle at -O3. The facade beside `compiler` serves the result too."""
    out_bin, facade = out_dir / "rattle", compiler.parent / "libantt_facade.dylib"
    out_dir.mkdir(parents=True, exist_ok=True)
    if out_dir.samefile(compiler.parent):
        raise RuntimeError(f"{out_dir} holds the compiler that builds: name another folder")
    out_bin.unlink(missing_ok=True)
    if not facade.is_file():
        raise RuntimeError(f"{facade} is missing: the compiler and its library belong together")
    out_facade = out_dir / facade.name
    if out_facade.is_dir():
        raise IsADirectoryError(f"{out_facade} is a directory")
    t0 = time.monotonic()
    try:
        res = subprocess.run(optimized_command(compiler, out_bin, threads, variables or []), cwd=RATTLE_DIR, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"build -O3 failed (rc={res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        sys.stderr.write(res.stderr)
        shutil.copy2(facade, out_facade)
    except BaseException:
        out_bin.unlink(missing_ok=True)
        raise
    print(f"[optimized] built {out_bin} ({out_bin.stat().st_size:,} bytes in {time.monotonic() - t0:.0f}s)", flush=True)
    print(f"[optimized] sha256 = {sha256_file(out_bin)}", flush=True)
    return out_bin


def main() -> None:
    ap = argparse.ArgumentParser(description="Native macOS ARM64 multi-stage Rattle builder")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check-crate", help="Compile interface + codegen-interface + mir for a crate")
    p_check.add_argument("compiler", type=Path)
    p_check.add_argument("crate")
    p_check.add_argument("out_dir", type=Path)
    p_check.add_argument("-j", "--jobs", type=int, default=8)
    p_check.add_argument("--skip-existing", action="store_true")

    p_stage = sub.add_parser("build-rattle", help="Build full rattle compiler + libantt_facade.dylib")
    p_stage.add_argument("compiler", type=Path)
    p_stage.add_argument("stage_dir", type=Path)
    p_stage.add_argument("-j", "--jobs", type=int, default=8)
    p_stage.add_argument("--dylib", type=Path, default=None, help="take this libantt_facade.dylib, and build none")
    p_stage.add_argument("--skip-existing", action="store_true")
    for p in (p_check, p_stage):
        p.add_argument("--older-compiler", action="store_true",
                       help="COMPILER is from before `interface` took `--target arm64-macos`, so leave that out")

    p_facade = sub.add_parser("facade", help="Build only libantt_facade.dylib from an antt.shims file")
    p_facade.add_argument("shims", type=Path)
    p_facade.add_argument("out_dylib", type=Path)

    p_self = sub.add_parser("self-host", help="Run Stage 2 -> Stage 3 -> Stage 4 fixed-point self-hosting")
    p_self.add_argument("stage1_bootstrap", type=Path)
    p_self.add_argument("-j", "--jobs", type=int, default=8)

    p_opt = sub.add_parser("build-optimized", help="Build the whole compiler once more, at -O3, with a finished one")
    p_opt.add_argument("compiler", type=Path, help="A finished compiler of this tree, with libantt_facade.dylib beside it")
    p_opt.add_argument("out_dir", type=Path)
    p_opt.add_argument("-j", "--threads", type=int, default=4)

    p_man = sub.add_parser("write-manifest", help="Write a Stage 0 crates.manifest for any crate target")
    p_man.add_argument("crate", help="Target crate (e.g. compiler/cli/bootstrap)")
    p_man.add_argument("output", type=Path, help="Output manifest path")

    args = ap.parse_args()
    if args.cmd == "check-crate":
        compile_graph(
            args.compiler.resolve(),
            args.crate,
            args.out_dir.resolve(),
            jobs=args.jobs,
            skip_existing=args.skip_existing,
            target=None if args.older_compiler else TARGET,
        )
    elif args.cmd == "build-rattle":
        build_rattle_stage(
            args.compiler.resolve(),
            args.stage_dir.resolve(),
            jobs=args.jobs,
            dylib_source=args.dylib.resolve() if args.dylib else None,
            skip_existing=args.skip_existing,
            target=None if args.older_compiler else TARGET,
        )
    elif args.cmd == "facade":
        build_facade_dylib(args.shims.resolve(), args.out_dylib.resolve())

    elif args.cmd == "self-host":
        stage1 = args.stage1_bootstrap.resolve()
        s2_dir = REPO_DIR / "build" / "stage2"
        s3_dir = REPO_DIR / "build" / "stage3"
        s4_dir = REPO_DIR / "build" / "stage4"

        print("=== STAGE 2: stage1/bootstrap -> stage2/rattle ===", flush=True)
        s2_bin, s2_dylib = build_rattle_stage(stage1, s2_dir, jobs=args.jobs)

        print("=== STAGE 3: stage2/rattle -> stage3/rattle ===", flush=True)
        s3_bin, s3_dylib = build_rattle_stage(s2_bin, s3_dir, jobs=args.jobs, dylib_source=s2_dylib)

        print("=== STAGE 4: stage3/rattle -> stage4/rattle ===", flush=True)
        s4_bin, s4_dylib = build_rattle_stage(s3_bin, s4_dir, jobs=args.jobs, dylib_source=s2_dylib)

        h3 = sha256_file(s3_bin)
        h4 = sha256_file(s4_bin)
        print(f"[fixed-point] stage3 sha256 = {h3}", flush=True)
        print(f"[fixed-point] stage4 sha256 = {h4}", flush=True)
        if h3 != h4:
            raise RuntimeError(f"Stage 3 and Stage 4 binaries differ! ({h3} != {h4})")
        print("[fixed-point] SUCCESS: Stage 3 == Stage 4 BYTE-FOR-BYTE IDENTICAL!", flush=True)

        final_bin = REPO_DIR / "build" / "rattle"
        final_dylib = REPO_DIR / "build" / "libantt_facade.dylib"
        shutil.copy2(s4_bin, final_bin)
        shutil.copy2(s4_dylib, final_dylib)
        os.chmod(final_bin, 0o755)
        print(f"[install] installed {final_bin} and {final_dylib}", flush=True)
    elif args.cmd == "build-optimized":
        build_optimized(args.compiler.resolve(), args.out_dir.resolve(), args.threads)
    elif args.cmd == "write-manifest":
        crates = gs.all_crates(args.crate)
        lines = []
        for c in crates:
            deps = " ".join(crate_name(d) for d in gs.deps_of(c))
            line = f"{crate_name(c)} {gs.crate_root(c)}"
            if deps:
                line += f" {deps}"
            lines.append(line)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"[manifest] wrote {args.output} ({len(lines)} crates)", flush=True)


if __name__ == "__main__":
    try:
        main()
    except OlderCompiler as error:
        sys.exit(f"error: {error}")
