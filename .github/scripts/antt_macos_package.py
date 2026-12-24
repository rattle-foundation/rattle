#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The AnTT package for macOS on Apple silicon, made on a GitHub runner by .github/workflows/antt-macos-package.yml.

  antt_macos_package.py patch ANTT_DIR VERSION
      The one change that a package build makes to antt/: the version of the crate antt-cli (0.0.0 in the repository), in
      crates/antt-cli/Cargo.toml and Cargo.lock, so that `antt --version` says what it is and --locked still holds.
  antt_macos_package.py pack BINDIR OUTDIR
      Lays out OUTDIR/antt-aarch64-macos/ like the Linux package and writes OUTDIR/antt-aarch64-macos.tar.gz and
      OUTDIR/antt-aarch64-macos.tar.gz.sha256. Environment: COMMIT (40 hex), VERSION, VERSION_LINE (the first line that
      `antt --version` printed), NOTES (a text file with the facts of the build, put into BUILD-INFO.md), SOURCE_DATE_EPOCH.
      Runs `cargo metadata` in antt/ for the crates whose licenses go with the programs (TRIPLE names another target).

The sources are those of the checkout that this script lies in, or of SOURCE_ROOT; the package's README lies beside the script.
Standard library only. The same input gives the same bytes: members sorted, owner root, times set to SOURCE_DATE_EPOCH, gzip header time 0.
`--target NAME` (default aarch64-macos) names the package; a test on Linux uses it to run this script with Linux programs."""
import gzip, hashlib, io, json, os, pathlib, re, shutil, subprocess, sys, tarfile

ROOT = pathlib.Path(os.environ.get("SOURCE_ROOT") or pathlib.Path(__file__).resolve().parents[2])
TEXT = pathlib.Path(__file__).resolve().parents[1] / "release/antt-macos"


def patch(antt, version):
    antt = pathlib.Path(antt)
    toml = antt / "crates/antt-cli/Cargo.toml"
    text = toml.read_text(encoding="utf-8")
    old = 'name = "antt-cli"\nedition.workspace = true\n'
    assert text.count(old) == 1, "antt-cli/Cargo.toml is not as expected"
    toml.write_bytes(text.replace(old, f'name = "antt-cli"\nversion = "{version}"\nedition.workspace = true\n').encode())
    lock = antt / "Cargo.lock"
    text = lock.read_text(encoding="utf-8")
    old = 'name = "antt-cli"\nversion = "0.0.0"\n'
    assert text.count(old) == 1, "Cargo.lock is not as expected"
    lock.write_bytes(text.replace(old, f'name = "antt-cli"\nversion = "{version}"\n').encode())
    print("antt-cli version is now", version)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


LICENSE_FILE = re.compile(r"(?i)^(licen[cs]e|copying|copyright|notice|unlicense)")


def crate_licenses(stage, triple):
    """licenses/antt-crates: the license files of each crate from outside that antt or antt-core links, from the crate's own folder."""
    out = subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", triple],
                         cwd=ROOT / "antt", check=True, stdout=subprocess.PIPE).stdout
    data = json.loads(out)
    packages = {p["id"]: p for p in data["packages"]}
    nodes = {n["id"]: n for n in data["resolve"]["nodes"]}
    todo = [i for i, p in packages.items() if p["source"] is None and p["name"] in ("antt", "antt-core")]
    assert len(todo) == 2, "the packages antt and antt-core are not both there"
    linked = set()
    while todo:
        i = todo.pop()
        if i not in linked:
            linked.add(i)
            todo += [d["pkg"] for d in nodes[i]["deps"] if any(k["kind"] is None for k in d["dep_kinds"])]
    rows = []
    for p in sorted((packages[i] for i in linked if packages[i]["source"]), key=lambda p: (p["name"], p["version"])):
        folder = pathlib.Path(p["manifest_path"]).parent
        files = [f for f in sorted(folder.rglob("*"))
                 if f.is_file() and LICENSE_FILE.match(f.name) and f.suffix not in (".rs", ".c", ".h")]
        if not files:
            sys.exit(f"the crate {p['name']} {p['version']} has no license file")
        for f in files:
            to = stage / "licenses/antt-crates" / f"{p['name']}-{p['version']}" / f.relative_to(folder)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to)
        rows.append(f"| {p['name']} | {p['version']} | {p['license']} |")
    assert any(r.startswith("| libmimalloc-sys |") for r in rows), "mimalloc is linked, and is not in the list"
    (stage / "licenses/antt-crates/README.md").write_bytes((
        "# The crates that `antt` and `antt-core` link\n\nEach has a folder here with its license files, unchanged.\n\n"
        "| Crate | Version | License |\n|---|---|---|\n" + "\n".join(rows) + "\n").encode())


def pack(bindir, outdir, target="aarch64-macos"):
    commit, version = os.environ["COMMIT"], os.environ["VERSION"]
    assert re.fullmatch(r"[0-9a-f]{40}", commit), "COMMIT is not a full commit id"
    assert re.fullmatch(r"0\.1\.0-preview\.[0-9]+|[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?", version), "VERSION"
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    name = f"antt-{target}"
    bindir, outdir = pathlib.Path(bindir), pathlib.Path(outdir)
    stage = outdir / name
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    for exe in ("antt", "antt-core"):
        shutil.copy2(bindir / exe, stage / exe)
        (stage / exe).chmod(0o755)
    shutil.copytree(ROOT / "antt/lib", stage / "lib", symlinks=False)
    for f in (stage / "lib").rglob("*"):  # a link that was checked out as a text file would be a dangling copy
        if f.is_file() and f.stat().st_size < 300:
            t = f.read_text(errors="replace")
            if t.startswith(("../", "./")) and "\n" not in t.strip():
                sys.exit(f"{f} is a symbolic link that is a text file here")
    shutil.copy2(ROOT / "LICENSE", stage / "LICENSE")
    shutil.copy2(ROOT / "NOTICE", stage / "NOTICE")
    shutil.copy2(ROOT / "antt/NOTICE.md", stage / "NOTICE-antt.md")
    third = ROOT / "antt/third_party"
    for d in sorted(third.iterdir()) if third.is_dir() else []:
        for f in sorted(d.iterdir()) if d.is_dir() else []:
            if f.is_file() and f.name.upper().startswith(("LICENSE", "LICENCE", "COPYRIGHT", "NOTICE")):
                (stage / "licenses/third_party" / d.name).mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, stage / "licenses/third_party" / d.name / f.name)
    crate_licenses(stage, os.environ.get("TRIPLE", "aarch64-apple-darwin"))
    # the first proof is the project of antt/docs/first-proof; the refused one has lost the `ap suc` of one line
    first = ROOT / "antt/docs/first-proof"
    for example in ("first-proof", "wrong-proof"):
        (stage / "examples" / example / "src").mkdir(parents=True)
        shutil.copy2(first / "antt-project.json", stage / "examples" / example / "antt-project.json")
    lib = (first / "src/Lib.antt").read_text(encoding="utf-8")
    broken = lib.replace("plus_zero (suc n) = ap suc (plus_zero n)", "plus_zero (suc n) = plus_zero n")
    assert broken != lib, "antt/docs/first-proof/src/Lib.antt has changed: update the refused example"
    (stage / "examples/first-proof/src/Lib.antt").write_bytes(lib.encode())
    (stage / "examples/wrong-proof/src/Lib.antt").write_bytes(broken.encode())
    (stage / "VERSION").write_bytes(f"version {version}\ncommit {commit}\nrepository https://github.com/rattle-foundation/rattle\n".encode())
    readme = (TEXT / "README.md").read_text(encoding="utf-8")
    (stage / "README.md").write_bytes(readme.replace("@VERSION@", version).replace("@COMMIT@", commit).replace("@SHORT@", commit[:12]).encode())

    def rows(skip):
        return "\n".join(f"{sha(p)} *{p.relative_to(stage).as_posix()}"
                         for p in sorted(stage.rglob("*")) if p.is_file() and p.name not in skip)

    notes = pathlib.Path(os.environ["NOTES"]).read_text(encoding="utf-8").strip()
    info = f"""# Build information

| | |
|---|---|
| Package | AnTT for macOS on Apple silicon (arm64) |
| Version | {version} |
| Source | commit `{commit}` of rattle-foundation/rattle, folder `antt/`. One change: the version of the crate `antt-cli` is `{version}+{commit[:12]}` (it is `0.0.0` in the repository), in `crates/antt-cli/Cargo.toml` and `Cargo.lock`, so that `antt --version` says what it is |
| Version line | `{os.environ.get("VERSION_LINE", "(not recorded)")}` |

{notes}

The files of `lib` that are symbolic links in the repository are copies of their targets here.

## SHA-256 of every file

(`BUILD-INFO.md` cannot hold its own checksum, and `SHA256SUMS` lists every other file; the checksum of the whole archive is beside the download.)

```
{rows(("BUILD-INFO.md", "SHA256SUMS"))}
```
"""
    (stage / "BUILD-INFO.md").write_bytes(info.encode())
    (stage / "SHA256SUMS").write_bytes((rows(("SHA256SUMS",)) + "\n").encode())

    archive = outdir / f"{name}.tar.gz"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for path in [stage] + sorted(stage.rglob("*")):
            info_ = tar.gettarinfo(str(path), arcname=path.relative_to(outdir).as_posix())
            info_.uid = info_.gid = 0
            info_.uname = info_.gname = ""
            info_.mtime = epoch
            info_.pax_headers = {}
            if path.is_dir():
                info_.mode = 0o755
            else:
                info_.mode = 0o755 if path.name in ("antt", "antt-core") else 0o644
            if path.is_file():
                with open(path, "rb") as f:
                    tar.addfile(info_, f)
            else:
                tar.addfile(info_)
    with open(archive, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, compresslevel=9, filename="") as z:
        z.write(buffer.getvalue())
    digest = sha(archive)
    (outdir / f"{archive.name}.sha256").write_bytes(f"{digest} *{archive.name}\n".encode())
    print(archive, archive.stat().st_size, digest)


if __name__ == "__main__":
    args = sys.argv[1:]
    target = "aarch64-macos"
    if "--target" in args:
        i = args.index("--target")
        target = args[i + 1]
        del args[i:i + 2]
    if args[:1] == ["patch"] and len(args) == 3:
        patch(args[1], args[2])
    elif args[:1] == ["pack"] and len(args) == 3:
        pack(args[1], args[2], target)
    else:
        sys.exit(__doc__)
