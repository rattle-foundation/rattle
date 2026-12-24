#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""winget.py TAG SHA256SUMS OUT: writes the three winget manifests of a release into the folder OUT.

    python3 rattle/bootstrap/release/winget.py v0.1.0-preview.2 SHA256SUMS OUT

SHA256SUMS is the file of the release page of TAG. The hash of the Windows zip is read from it, and nothing is fetched.
The zip has to hold cargo-rattle.exe, which preview 1 did not.

On a clean Windows, `winget validate OUT` and `winget install --manifest OUT` come first (the second one after
`winget settings --enable LocalManifestFiles` as administrator). Then the files go to manifests/r/RattleFoundation/Rattle/VERSION/
in a pull request to microsoft/winget-pkgs.
"""
import re
import sys
from pathlib import Path

REPOSITORY = "https://github.com/rattle-foundation/rattle"
ZIP = "rattle-x86_64-windows.zip"
FOLDER = ZIP.removesuffix(".zip")
IDENTIFIER = "RattleFoundation.Rattle"
SCHEMA = "1.10.0"
# cargo-rattle is a Python program, and needs 3.11 or later.
PYTHON = "Python.Python.3.13"


def zip_hash(sums):
    found = [line.split()[0] for line in sums.splitlines() if line.split()[1:] in ([ZIP], ["*" + ZIP])]
    if len(found) != 1:
        raise ValueError(f"SHA256SUMS has {len(found)} lines for {ZIP}, not 1")
    if not re.fullmatch(r"[0-9a-f]{64}", found[0]):
        raise ValueError(f"the hash of {ZIP} is not 64 hex digits: {found[0]}")
    return found[0]


def manifest(kind, version, body):
    return (f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.{kind}.{SCHEMA}.schema.json\n"
            f"PackageIdentifier: {IDENTIFIER}\nPackageVersion: {version}\n{body}"
            f"ManifestType: {kind}\nManifestVersion: {SCHEMA}\n")


def manifests(tag, sums):
    """The text of each manifest by its file name."""
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(-preview\.[0-9]+)?", tag) or tag == "v0.1.0-preview.1":
        raise ValueError(f"not a tag of a release whose zip holds cargo-rattle.exe: {tag}")
    version = tag.removeprefix("v")
    # ArchiveBinariesDependOnPath puts the unpacked folder on PATH. Without it winget links each program into a folder of
    # its own, where cargo-rattle.exe finds no cargo-rattle and rattle.exe no rattle_host.dll.
    installer = f"""InstallerType: zip
NestedInstallerType: portable
NestedInstallerFiles:
- RelativeFilePath: {FOLDER}\\cargo-rattle.exe
- RelativeFilePath: {FOLDER}\\rattle.exe
ArchiveBinariesDependOnPath: true
Dependencies:
  PackageDependencies:
  - PackageIdentifier: {PYTHON}
Installers:
- Architecture: x64
  InstallerUrl: {REPOSITORY}/releases/download/{tag}/{ZIP}
  InstallerSha256: {zip_hash(sums)}
"""
    locale = f"""PackageLocale: en-US
Publisher: Rattle Foundation
PackageName: Rattle
PackageUrl: {REPOSITORY}
License: Apache-2.0
LicenseUrl: {REPOSITORY}/blob/{tag}/LICENSE
ShortDescription: Rattle compiler for Windows. Nothing it builds there is proved; it is for trying Rattle out, not for real use.
ReleaseNotesUrl: {REPOSITORY}/releases/tag/{tag}
"""
    return {
        f"{IDENTIFIER}.yaml": manifest("version", version, "DefaultLocale: en-US\n"),
        f"{IDENTIFIER}.installer.yaml": manifest("installer", version, installer),
        f"{IDENTIFIER}.locale.en-US.yaml": manifest("defaultLocale", version, locale),
    }


def main(args):
    if len(args) != 3:
        sys.exit(__doc__)
    tag, sums, out = args
    try:
        files = manifests(tag, Path(sums).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        sys.exit(f"winget.py: {e}")
    Path(out).mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (Path(out) / name).write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(sys.argv[1:])
