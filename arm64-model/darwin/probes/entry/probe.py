# SPDX-License-Identifier: Apache-2.0
"""Observe the entry state of a native Apple silicon process before its first frame."""
import hashlib
import platform
import sys
import struct
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The stage-a compiler and the two-byte sum example have different entry offsets.
WORDS = {
    0x9005C: (0x1000001B, 0xD2800B89, 0xF2A00129, 0xCB09037B, 0xAA0103F3, 0xAA0203F4),
    0xC314: (0x1000001B, 0xD2986289, 0xF2A00009, 0xCB09037B, 0xAA0103F3, 0xAA0203F4),
}


def main_command(image):
    magic, cpu, _, kind, count, size, _, _ = struct.unpack_from("<8I", image)
    if (magic, cpu, kind) != (0xFEEDFACF, 0x100000C, 2):
        raise ValueError("expected a thin arm64 Mach-O executable")
    pos = 32
    entries = []
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", image, pos)
        if length < 8 or pos + length > 32 + size:
            raise ValueError("bad load command")
        if cmd == 0x80000028:
            if length != 24:
                raise ValueError("bad LC_MAIN")
            entries.append(struct.unpack_from("<QQ", image, pos + 8))
        pos += length
    if pos != 32 + size or len(entries) != 1:
        raise ValueError("expected one LC_MAIN")
    return entries[0]


def check_image(image, offset, stack):
    entry, requested = main_command(image)
    if requested != stack:
        raise ValueError("unexpected stack request")
    if struct.unpack_from("<6I", image, entry + 16) != WORDS[offset]:
        raise ValueError("unexpected entry instructions")
    return entry


def report(line, argc, envc, entry, stack):
    fields = dict(item.split("=") for item in line.split())
    if int(fields["entry"]) != entry:
        raise ValueError("entry displacement differs from LC_MAIN")
    if int(fields["stack"]) < stack or int(fields["available"]) <= 0:
        raise ValueError("stack smaller than requested or exhausted")
    if tuple(int(fields[k]) for k in ("argc", "env", "aligned", "vectors")) != (argc, envc, 1, 1):
        raise ValueError("argument or environment mismatch")


def must_reject(reason, check, *args):
    try:
        check(*args)
    except ValueError as error:
        if str(error) == reason:
            print("rejected", reason)
            return
        raise
    raise AssertionError("accepted control for " + reason)


def run(directory, offset, stack, misaligned=False):
    exe = directory / f"entry-{offset}-{stack}-{int(misaligned)}"
    flags = ["-Wl,-stack_size,0x2000000"] if stack else []
    if misaligned:
        flags.append("-DREPORT_MISALIGNED_SP")
    subprocess.run(["cc", "-arch", "arm64", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    f"-DENTRY_OFFSET={offset}", HERE / "main.S", HERE / "inspect.c",
                    "-o", exe, *flags], check=True)
    verify = ["codesign", "--verify", "--strict"]
    subprocess.run([*verify, exe], check=True)
    image = exe.read_bytes()
    entry = check_image(image, offset, stack)
    if misaligned:
        result = subprocess.run([exe], env={}, timeout=10)
        if result.returncode != 1:
            raise ValueError("wrong result for reported SP minus eight")
        print("rejected reported SP minus eight")
        return
    print(f"operand {offset:#x}, LC_MAIN {entry:#x}, stack request {stack}")
    for args in ([], ["", "two words", "π"]):
        for env in ({}, {"FIRST": "one", "SECOND": ""}):
            result = subprocess.run([exe, *args], env=env, text=True, capture_output=True,
                                    check=True, timeout=10)
            report(result.stdout, 1 + len(args), len(env), entry, stack)
            print(result.stdout.strip())
    must_reject("unexpected stack request", check_image, image, offset, stack ^ (32 << 20))
    must_reject("entry displacement differs from LC_MAIN", report, result.stdout, 4, 2, entry + 4, stack)
    # Only ask codesign to examine the altered copy. Never launch it.
    changed = bytearray(image)
    changed[entry + 16] ^= 1
    copy = exe.with_suffix(".changed")
    copy.write_bytes(changed)
    copy.chmod(0o700)
    rejected = subprocess.run([*verify, copy], capture_output=True, timeout=10)
    if rejected.returncode != 1:
        raise ValueError("expected codesign verification failure")
    print("rejected modified signed bytes")


def matches_entry(image, offset):
    entry, _ = main_command(image)
    return entry == offset and struct.unpack_from("<6I", image, entry) == WORDS[offset]


def match(path, offset, expected):
    image = path.read_bytes()
    digest = hashlib.sha256(image).hexdigest()
    if digest != expected:
        raise ValueError("wrong image hash")
    entry, stack = main_command(image)
    words = struct.unpack_from("<6I", image, entry)
    if not matches_entry(image, offset):
        raise ValueError("unexpected original image entry")
    altered = bytearray(image)
    for bit in range(192):
        altered[entry + bit // 8] ^= 1 << (bit % 8)
        if matches_entry(altered, offset):
            raise ValueError("altered instruction matched")
        altered[entry + bit // 8] ^= 1 << (bit % 8)
    print(path.name, digest, hex(entry), stack, *(hex(w) for w in words), "192 changes rejected")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--match":
        match(Path(sys.argv[2]), 0x9005C,
              "0ed91e370aab1cae09774f27a8dbc8db6ccfc3412e4aacaa99b9107523b0379f")
        match(Path(sys.argv[3]), 0xC314,
              "a2418800b6c75c3bc1728bbab0edb35382a0efb817b25e79ba39bd6d7e861081")
        sys.exit(0)
    if len(sys.argv) != 1:
        raise SystemExit("usage: probe.py [--match STAGE_A FILE_SUM]")
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("run on Apple silicon with native Python and Xcode command line tools")
    print(platform.mac_ver()[0], platform.machine(), subprocess.check_output(["sw_vers", "-buildVersion"], text=True).strip())
    print(subprocess.check_output(["cc", "--version"], text=True).splitlines()[0])
    for name in ("main.S", "inspect.c", "probe.py"):
        print(name, hashlib.sha256((HERE / name).read_bytes()).hexdigest())
    with tempfile.TemporaryDirectory() as tmp:
        for entry_offset in WORDS:
            for requested_stack in (0, 32 << 20):
                run(Path(tmp), entry_offset, requested_stack)
        run(Path(tmp), 0x9005C, 0, misaligned=True)
