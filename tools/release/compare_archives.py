#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Compare two release archives and say whether they hold the same members."""

import argparse
import hashlib
import lzma
import stat
import sys
import tarfile
import zipfile
import zlib

from compare_compiler import CHUNK, describe, difference


class Member:
    """The comparable properties of one archive member: its kind, its executable bits, its link
    target, the raw TarInfo or ZipInfo used to open its content, and for a tar file the SHA-256 of
    that content."""

    def __init__(self, kind, raw, executable=0, target=None, digest=None):
        self.kind = kind
        self.raw = raw
        self.executable = executable
        self.target = target
        self.digest = digest


def tar_kind(member):
    """The kind of a tar member, as a word for messages."""
    if member.isfile():
        return "file"
    if member.isdir():
        return "directory"
    if member.issym():
        return "symlink"
    if member.islnk():
        return "hardlink"
    if member.isfifo():
        return "fifo"
    if member.ischr():
        return "character device"
    if member.isblk():
        return "block device"
    return f"unknown type {member.type!r}"


def zip_kind(member):
    """The kind of a zip member, as a word for messages."""
    if member.is_dir():
        return "directory"
    mode = member.external_attr >> 16
    kind = stat.S_IFMT(mode)
    if kind == stat.S_IFLNK:
        return "symlink"
    if kind in (0, stat.S_IFREG):
        return "file"
    if kind == stat.S_IFDIR:
        return "directory"
    if kind == stat.S_IFIFO:
        return "fifo"
    if kind == stat.S_IFCHR:
        return "character device"
    if kind == stat.S_IFBLK:
        return "block device"
    if kind == stat.S_IFSOCK:
        return "socket"
    return f"unknown mode {mode:o}"


def tar_member(tar, member):
    kind = tar_kind(member)
    if kind == "file":
        content = hashlib.sha256()
        with tar.extractfile(member) as stream:
            while chunk := stream.read(CHUNK):
                content.update(chunk)
        return Member(kind, member, executable=member.mode & 0o111, digest=content.digest())
    if kind in ("symlink", "hardlink"):
        return Member(kind, member, target=member.linkname)
    return Member(kind, member)


def zip_target(package, member):
    """The link target stored as a zip symlink member's content: a short path, read in chunks."""
    parts = []
    size = 0
    with package.open(member) as stream:
        while chunk := stream.read(CHUNK):
            size += len(chunk)
            if size > CHUNK:
                raise ValueError(f"{member.filename}: link target is too long")
            parts.append(chunk)
    return b"".join(parts).decode("utf-8", "surrogateescape")


def zip_member(package, member):
    kind = zip_kind(member)
    if kind == "file":
        return Member(kind, member, executable=(member.external_attr >> 16) & 0o111)
    if kind == "symlink":
        return Member(kind, member, target=zip_target(package, member))
    return Member(kind, member)


def index_tar(tar, archive):
    """Index a tar archive's members by name, in one pass from its start to its end: going back in a
    compressed tar means decompressing it from the start again."""
    members = {}
    for member in tar:
        if member.name in members:
            raise ValueError(f"{archive}: {member.name} appears more than once")
        members[member.name] = tar_member(tar, member)
    if not members:
        raise ValueError(f"{archive}: archive has no members")
    return members


def index_zip(package, archive):
    """Index a zip archive's members by name."""
    members = {}
    for member in package.infolist():
        if member.filename in members:
            raise ValueError(f"{archive}: {member.filename} appears more than once")
        members[member.filename] = zip_member(package, member)
    if not members:
        raise ValueError(f"{archive}: archive has no members")
    return members


def describe_content(name, mismatch):
    """What to print for a content difference in `name`: compare_compiler.describe's wording, but
    naming archives A and B instead of "released" and "rebuilt" when one file is shorter."""
    if type(mismatch) is int:
        return describe(name, mismatch)
    # `difference` returns a plain int for a differing byte and an Ended (an int subclass) when one
    # stream ended early; it called its first stream "released" (archive A) and its second "rebuilt"
    # (archive B), so say which archive ended early instead.
    shorter, longer = ("A", "B") if mismatch.side == "released" else ("B", "A")
    return (f"{name}: {shorter} is shorter: it ends at byte {int(mismatch)} (zero based) and {longer} has "
            f"{mismatch.extra} more byte{'' if mismatch.extra == 1 else 's'}")


def first_difference(members_a, members_b, compare_content):
    """Return a line about the first difference in sorted member name order, or None if both
    archives hold the same members. `compare_content(left, right)` compares two regular files."""
    for name in sorted(members_a.keys() | members_b.keys()):
        if name not in members_a:
            return f"{name}: only in B"
        if name not in members_b:
            return f"{name}: only in A"
        left, right = members_a[name], members_b[name]
        if left.kind != right.kind:
            return f"{name}: type differs: A has {left.kind}, B has {right.kind}"
        if left.kind == "file":
            if left.executable != right.executable:
                return (f"{name}: executable bits differ: A has 0o{left.executable:03o}, "
                        f"B has 0o{right.executable:03o}")
            same = left.digest is not None and left.digest == right.digest
            mismatch = None if same else compare_content(left, right)
            if mismatch is not None:
                return describe_content(name, mismatch)
        elif left.kind in ("symlink", "hardlink") and left.target != right.target:
            return f"{name}: link target differs: A has {left.target!r}, B has {right.target!r}"
        # Directories and other kinds have nothing further to compare.
    return None


def tar_mode(archive):
    """The tarfile mode for reading an archive with this suffix."""
    return "r:xz" if str(archive).endswith(".tar.xz") else "r:gz"


def compare_tar(archive_a, archive_b):
    with tarfile.open(archive_a, tar_mode(archive_a)) as tar_a, \
            tarfile.open(archive_b, tar_mode(archive_b)) as tar_b:
        members_a, members_b = index_tar(tar_a, archive_a), index_tar(tar_b, archive_b)

        def compare_content(left, right):
            with tar_a.extractfile(left.raw) as a, tar_b.extractfile(right.raw) as b:
                return difference(a, b)

        line = first_difference(members_a, members_b, compare_content)
        # Read both compressed streams to the end so a bad trailer is found, even when a
        # difference was already found.
        for opened in (tar_a, tar_b):
            while opened.fileobj.read(CHUNK):
                pass
        return line


def compare_zip(archive_a, archive_b):
    with zipfile.ZipFile(archive_a) as package_a, zipfile.ZipFile(archive_b) as package_b:
        members_a, members_b = index_zip(package_a, archive_a), index_zip(package_b, archive_b)

        def compare_content(left, right):
            with package_a.open(left.raw) as a, package_b.open(right.raw) as b:
                mismatch = difference(a, b)
                # Finish reading even on a mismatch so zipfile also checks both members' CRCs.
                while a.read(CHUNK):
                    pass
                while b.read(CHUNK):
                    pass
                return mismatch

        return first_difference(members_a, members_b, compare_content)


def archive_family(archive):
    """Return "tar" or "zip" for the archive's suffix; any other suffix is an error."""
    name = str(archive)
    if name.endswith((".tar.gz", ".tar.xz")):
        return "tar"
    if name.endswith(".zip"):
        return "zip"
    raise ValueError(f"{archive}: unknown suffix, expected .tar.gz, .tar.xz, or .zip")


def compare(archive_a, archive_b):
    """Return None if the two archives hold the same members, else a line about the first
    difference in sorted member name order."""
    family_a, family_b = archive_family(archive_a), archive_family(archive_b)
    if family_a != family_b:
        raise ValueError(f"cannot mix tar and zip: {archive_a} is {family_a}, {archive_b} is {family_b}")
    if family_a == "tar":
        return compare_tar(archive_a, archive_b)
    return compare_zip(archive_a, archive_b)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a", help="first release archive (.tar.gz, .tar.xz or .zip)")
    parser.add_argument("b", help="second release archive (.tar.gz, .tar.xz or .zip)")
    args = parser.parse_args()
    try:
        line = compare(args.a, args.b)
    except (OSError, EOFError, ValueError, RuntimeError, tarfile.TarError, zipfile.BadZipFile, zlib.error, lzma.LZMAError) as error:
        print(f"compare-archives: {error}", file=sys.stderr)
        return 2
    if line is None:
        print("same")
        return 0
    print(line)
    return 1


if __name__ == "__main__":
    sys.exit(main())
