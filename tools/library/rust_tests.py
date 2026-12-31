#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs the tests of Rust's own library with ours.

    python3 tools/library/rust_tests.py --rustc RUSTC --rattle RATTLE --std STD --tests DIR [--output DIR] [--jobs N] [FILE]...

Each `#[test]` of the files in FILES becomes a program of its own: the test, the items of its file that it needs, and a `main` that
calls it. rustc is the control. A test that doesn't build or doesn't pass with it, for example because it needs a nightly feature,
is left out. The others are built with Rattle and run.

RUSTC has to be the release VERSION. RATTLE and STD are `rattle` and `std/` of a package. DIR keeps the test files: one that isn't
there is fetched from Rust's repository, and each has to have the SHA-256 that stands here. RUST_TESTS.md, the table, and
rust_tests.txt, a line for each test that doesn't pass, go to `--output`, which is this folder unless said otherwise.

Exit status: 0 if both files are as they were, 1 if one has changed, 2 if the run can't be trusted.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import NoReturn

VERSION = "1.98.0"
SOURCE = "https://raw.githubusercontent.com/rust-lang/rust/{version}/library/{file}.rs"
FILES = {
    "alloctests/tests/arc": "8fb843ad124c81066e1dc32b16a6af05d64f23b780aa2d38734829276ae2efc6",
    "alloctests/tests/autotraits": "1c1b4c18b128d20185ff5b4dc0b44d856e9fbba1a174b475c2842e4cad526848",
    "alloctests/tests/borrow": "5164fc57027e1536234fed9eae1f0887056dd66c31c96c89f8016f29d20774b4",
    "alloctests/tests/boxed": "d9fe6c3809e97ee4211478e7dd748be5166b5e21d7c7fb052629fedb2c11bc9a",
    "alloctests/tests/c_str": "ec5c8fa703fbc3bbf4280176c32e70056e8915ce8e1cd19e189964a8301ac8cb",
    "alloctests/tests/c_str2": "fcb03642be7104513ee9e7cea0f1fd3393ee959c86d87be1fa866c0912afe55a",
    "alloctests/tests/collections/binary_heap": "d0dcc277ceca1f3422f27892fa90e9d6aca33011182860b4bc8b82c60c6ba256",
    "alloctests/tests/collections/eq_diff_len": "d3f9a5c5814f2e29b6c63f929e74ff94cad4022daaab5cecd4f82b00aeaa26f0",
    "alloctests/tests/cow_str": "24ea3283f866b1ec3cc522a5a2db27e4539d36fe15659b1de94b841760192ad8",
    "alloctests/tests/fmt": "3f4d01253f906ae0804c47f0d0b8233d7d770b5c3782772618658fef8721ed53",
    "alloctests/tests/misc_tests": "1426a19c359231d3f9f2305faf499140d30a976605c93ac71593e02a34f815b8",
    "alloctests/tests/rc": "73cfc71ad0c3e935feab43c9703f7de7778363e529bdb1df2c7c71c095bf0236",
    "alloctests/tests/slice": "26b9044a3d6e1101ea0f6dfa8657059b53adf1721a1a031ab34a2dbe91c7ff31",
    "alloctests/tests/str": "25e901fd978e628e9bcb395aa4b34a34296796e4a150598d76c65b081e8ada49",
    "alloctests/tests/string": "0bfbe1b51fd7cf950d1f68f85f7b3028b4fad75887d765be9a7b420cec00e1cb",
    "alloctests/tests/sync": "d400aa322f2a63bc8e7df3c0faa927289a1167b7334420c47f107493ffa52d84",
    "alloctests/tests/task": "08f5a2e11674ef8943c7377e6a966e8132034edd5b6ee4c066cccca4ac9dd607",
    "alloctests/tests/vec": "2a09aa048fa38e4c3f7d6ff2bf54b7922ba7732d1ce15b566161c3263f301dfb",
    "alloctests/tests/vec_deque": "2ef188791a91000206ab94fd7b9e38c495d82bb37712d93f2f834b3ec13f3125",
    "coretests/tests/alloc": "cd844dd970932f8ab048cb08e01126410c32df19b11873db7ade8c08b5d1e959",
    "coretests/tests/any": "7771c9ab1994fd5ec0d160ce52e06d1df3aee03c041b152db275e400ec712e93",
    "coretests/tests/array": "5fcb8b5c974f04bdabb0c978593129e3031053c19b7865dcdb106238ed125414",
    "coretests/tests/ascii": "c16829f459ad653aeea5243b01f423bcfa88f782fbea6fa504c898f4db2df36d",
    "coretests/tests/atomic": "b07737859df3e3a87f9624adf35e8ac1f5509d1cba453f00500fd1e6c8656a63",
    "coretests/tests/bool": "d00937e10187a8f6d23a762ba2f21e2a311d701f32edd27d5320910a83eab99f",
    "coretests/tests/cell": "a8952c0540e55cf6d67f6454c352694187768ffe24e15eb14842ac5afa356c7d",
    "coretests/tests/char": "00c46fa2191df96d8fb8374e8787442cd6cb0d60b3152aec2fd781f8de555738",
    "coretests/tests/clone": "7040fa03a55df2342dfecae805f16a578885f4c0a899f8f946c6d62bbc14736e",
    "coretests/tests/cmp": "6616acfea333e66942be67e81f187ac7c59c0c58a38a0428900b866ca41cc187",
    "coretests/tests/convert": "ac58150f16de0782b8a90f846d6eb89871a3c1b29b90375743ff79a029570fde",
    "coretests/tests/ffi/cstr": "5541f77243a61c84b453ca6b4ec62126264a6b4bee383a457289c00adb04024d",
    "coretests/tests/fmt/builders": "5f2105da909bcf3cfb8ec02f41f7469c39394020d1d9188bb21b6eeca70d5669",
    "coretests/tests/fmt/float": "cf38450686bf5cf99319fb8bbca00070d5044f28593179dce72ff7bb2f3a6138",
    "coretests/tests/fmt/mod": "bfb5a6bc05ff691ff0422841e2aefdc9ebfcf77748c1e806ebfaa695ea274806",
    "coretests/tests/fmt/num": "f7a22143494437c261f077e503bda5a9398a08e1226e08dd4ef6a2ed262115d2",
    "coretests/tests/hash/mod": "20c1955fab67bbaec771da695ce92be2f5f00a7c8eb3668e5b82c040f7e5b90c",
    "coretests/tests/hint": "bf2f4cd5ce916d82566bb9e40ffe8536a3ceedfbe5e4df2c365e785546978888",
    "coretests/tests/intrinsics": "202ca350c85be59b9c07d2946de4e0d6d0f2bd8242248ab0b45c06c7776110f5",
    "coretests/tests/iter/adapters/chain": "be798945af11b02de5559d80978c5861fa90f25e1f85fc2422decee656bb5030",
    "coretests/tests/iter/adapters/cloned": "416dc68429f7775331e90b616e5162d60ee1c024970bc4feb786c2aab16beeb7",
    "coretests/tests/iter/adapters/copied": "03e248d87f052fe660bf4c664290d93163b7f995fb5c18d7c0e1dba4accc57b6",
    "coretests/tests/iter/adapters/cycle": "a2b5aad6ec81cb3f560390c7265699fb7e41bc42330e5d3c7c51ecea43159ecf",
    "coretests/tests/iter/adapters/enumerate": "b08411e880e86babbd614f56065c868dd1938665f0954df1b75d362a0af1eb5f",
    "coretests/tests/iter/adapters/filter": "c96fb5506ed5805779cfa90c185661d55d8d3994686a3d693f64cd755e06ff55",
    "coretests/tests/iter/adapters/filter_map": "e93e992ce7edd72d5285a5e5a56011550f4c7c8f157c039eab3163c68f872a10",
    "coretests/tests/iter/adapters/flat_map": "b205acf36f752a2c662b8c8ecb10bd81dfd2716a0fe92b2c57fa07c2cbb90e96",
    "coretests/tests/iter/adapters/flatten": "e85c9f44efa72f0e131508d82771d0fe7f19811431a2bc1d04e3b5f1e3302de4",
    "coretests/tests/iter/adapters/fuse": "9e019345f1e6e1f22c480f49ba37649385f52eddf80b1f678f59f4d917b4f822",
    "coretests/tests/iter/adapters/inspect": "f34c98eebfd6a4864fc7bc6d1202b64415c50f3ca2d66f71f39006a1a30cfecd",
    "coretests/tests/iter/adapters/map": "832e608c5d43815feb34ff60c4faa3993bf89ad50a3c114472f0230f69a810f9",
    "coretests/tests/iter/adapters/peekable": "fda1d87ecbdb9d7f63cc113f2a4fedf6fd07d7427a64574fb143e92dbdf121e8",
    "coretests/tests/iter/adapters/scan": "a85b5ed4276ddab0bb955ff109f93a355dfc75f86d9fdd9959b96b7ab417d82a",
    "coretests/tests/iter/adapters/skip": "b6b949ceb0612807584a91971e6d836cda97a11ab895b1e35b3b284552edc1ac",
    "coretests/tests/iter/adapters/skip_while": "7079c03e459761ac973334c65317a4d9b7ec276b78972603eca3c918fd1d22d8",
    "coretests/tests/iter/adapters/step_by": "38949999b0f7e836e778dc107c63728351fc03351b89a0a8ccd9b36505601f10",
    "coretests/tests/iter/adapters/take": "1401eeb7910eb8a079ba821842b16c0c99bde868c468a13574adee3efab8006d",
    "coretests/tests/iter/adapters/take_while": "1d92c4b025be40181e5fa23437526185b29db93a7c9dd862dd8d211f2f325e8a",
    "coretests/tests/iter/adapters/zip": "5ec36997843b66c9cc824ceff72d90e3370ebb9f98069c94701460e4983420c7",
    "coretests/tests/iter/mod": "893a90ca27529b357809650717007102e7bf520fd7834a2c3aca45cbc8d2f554",
    "coretests/tests/iter/range": "39203987a2369e33f0813c4a6ad27ec1bf980167b8ac5caf3a1fd8ee66454bdd",
    "coretests/tests/iter/sources": "769e5a75d499ae407034b603e4e445feeb0f2660c7914cc4487ceaea7d9e0030",
    "coretests/tests/iter/traits/accum": "7ae10c335e31464cff177b9795361e4fda81a3383519979bc5278f1e41b3df72",
    "coretests/tests/iter/traits/double_ended": "5902cd8677bd1abc39503f67b8599c53b1d1af2bc498756e5a49973204ec5c42",
    "coretests/tests/iter/traits/iterator": "4fce01c2587220fc14096ad78cdd175485983ff005d3c3d267a89136fca635c5",
    "coretests/tests/lazy": "cd4ea544b86bfaa202a8dee411ecfa52862761abb3a15084ed97b04687427827",
    "coretests/tests/macros": "633c11f032a6a071963e28e5781a8881a743d393ef458643c82b650ffd8e7236",
    "coretests/tests/mem": "b3b522226f26a2e21cb294ba8d118492018e007f48ee99966a0c53f826427151",
    "coretests/tests/net/ip_addr": "9e2a209d9ec8342d81a96f8ab8e25484db7a24e62a52528b0bf4cbfb75063b82",
    "coretests/tests/net/parser": "cd5021af8e01adecbbef8c7c440ba77e7d013f5a227d28c8c29be69a24fa0de1",
    "coretests/tests/net/socket_addr": "5c10f815fa17c19148fdffc7dab620ed9044417872972334ecba02b7811e7d79",
    "coretests/tests/nonzero": "f777647b76340532ec3a3255ec4ddcc2f31cf07da38e3bf6f07c1ebe19fb488a",
    "coretests/tests/num/float_iter_sum_identity": "eae3c9e9a6dbe77138c0484ae48830cb8d7a98d7e06bbc5c88fda8f35b69052e",
    "coretests/tests/num/i32": "dc40df0e2b655db6b6b7a44f98191180fd8ebf34fdbe5dca30910bd6c8df8ab5",
    "coretests/tests/num/int_log": "8b850c33da2a79da293ad91ea649b4b8807adff0246af900f5e5f6457906bd44",
    "coretests/tests/num/midpoint": "3a6d78c663a3c9404feac1ea7dd4c948d7c7f4f6847cbd05b7bfc6b696299a51",
    "coretests/tests/num/nan": "18d444737a843b4e3ce7ea3e70b6a30bea8d92ec1ab396a78c707396722379ab",
    "coretests/tests/num/wrapping": "2065695a408bbdbc8e0b3df30974a433a2e78ef90abd8ff0844cae7bcbd1ef28",
    "coretests/tests/ops": "aabc91adc515a31da83a8ff8a06349ea9e6a590d083676ae9f16c9ddd565576b",
    "coretests/tests/ops/control_flow": "94ce10511dc735fdfa9becb801957e82016c899716c5ef3883306a38a081a149",
    "coretests/tests/option": "eae699e4933d809379c44e8bad45ba7c7145fb036dbd7e98636eab4a0701f9f6",
    "coretests/tests/panic/location": "c9c128116677712ad435475b182f6248897cf671b4762c88e4c29e1c5a999e13",
    "coretests/tests/pin": "0916b37b032d4636f9062adbb1c320f647022f2157d6620c1c419147f9435040",
    "coretests/tests/pin_macro": "863a6cc5e1baea05ab0aa6cb453d6ae04f39f386c16db35e4a457feafeacec40",
    "coretests/tests/ptr": "4153805f5abb76f79dfc95b6e4f41053e0c5ec480d1268a32a5f40599126ee2d",
    "coretests/tests/result": "396549d96bac5b9752d507c470ded25e0d99fcdafbd98bb7542490be00cf0b2a",
    "coretests/tests/slice": "84eda571faeca8e17faa6909aaba30dc621b9499feefc9857cd6cfba5cfb44a6",
    "coretests/tests/str_lossy": "ddbbecc5219fcbb53bdb3c0563c696b1479a6053c510c2d082f8e0c0ecf46a9a",
    "coretests/tests/task": "b81b4c72d5d307bd0f5e357484d4f4eabe6996190c0f71a1fb47b7b4268b084b",
    "coretests/tests/time": "e43ac73c5c17279b6185071a1703e8d28ce90a5f635308529eab2a3533fb25af",
    "coretests/tests/tuple": "3d0a2d7c455716283986e741974c4e7821a23e81ea05f63cd5c71dbe3073f2fb",
    "coretests/tests/unicode": "588264591c3aca4877029cd788e4563784b03e9ba8ae1a5dc552209a89bd47b6",
}
LIBRARIES = ("core", "os", "access", "heap", "global", "alloc", "std")
# How a panic ends a program: rustc's exits with 101, ours by an illegal instruction, which a shell calls 132.
RUST_PANIC, RATTLE_PANIC = (101,), (-4, 132)
PASSES, FAILS, NO_BUILD, LEFT_OUT = "passes", "fails", "doesn't build", "left out"

# What may hide a bracket or a semicolon (a comment, a string, a character), and the brackets and semicolons themselves.
TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|b?r(\#*)".*?"\1|b?"(?:\\.|[^"\\])*"|b?'(?:\\[^\n]*?|[^\\'\n])'|[{}()\[\];]""", re.S)
LEADING = re.compile(r"(?:\s|//[^\n]*\n|/\*.*?\*/|#\[(?:[^\[\]]|\[[^\]]*\])*\])*", re.S)
NAMED = re.compile(r"(?:pub(?:\([^)]*\))? )?(?:unsafe |const (?=fn|unsafe))*(?:fn|struct|enum|union|trait|const|static(?: mut)?|type|mod|macro_rules!) *(\w+)")
WORD = re.compile(r"[A-Za-z_]\w*")

Item = collections.namedtuple("Item", "attributes code name")
Test = collections.namedtuple("Test", "file name program panics message")
Result = collections.namedtuple("Result", "test verdict reason")


def stop(message: str) -> NoReturn:
    """Ends a run that can't be trusted."""
    print(message, file=sys.stderr)
    raise SystemExit(2)


def expected(file: str, name: str, attributes: str) -> tuple[bool, str, str]:
    """Whether a test should panic, the message that Rust looks for (nothing if any will do), and the attributes without that."""
    found = re.search(r'#\[should_panic(?:\s*\(\s*expected\s*=\s*"((?:\\.|[^"\\])*)"\s*,?\s*\)|\s*=\s*"((?:\\.|[^"\\])*)")?\s*\]', attributes)
    if not found:
        if "should_panic" in attributes:
            stop(f"{file} {name}: this form of `should_panic` isn't known, so its message would not be checked")
        return False, "", attributes
    return True, re.sub(r"\\(.)", r"\1", found[1] or found[2] or ""), attributes.replace(found[0], "")


def items(text: str) -> list[Item]:
    """The items of a file, without the attributes of the file itself. An item ends at a `;` or a `}` outside all brackets."""
    text = re.sub(r"^//!.*\n", "", text, flags=re.M)
    found, start, depth = [], 0, 0
    for token in TOKEN.finditer(text):
        if token[0] in ("{", "(", "["):
            depth += 1
        elif token[0] in ("}", ")", "]"):
            depth -= 1
        if depth or token[0] not in (";", "}", "]"):
            continue
        whole = text[start:token.end()]
        attributes = LEADING.match(whole)[0]
        code = whole[len(attributes):]
        if token[0] == "]" and not code.startswith("#!["):
            continue  # an attribute of an item, or a type such as `[u8; 2]` within one
        if token[0] == "}" and re.match(r"\s*[;)]", text[token.end():]):
            continue  # `const X: T = T { .. };`
        start = token.end()
        if not code.startswith("#!["):
            name = NAMED.match(code)
            found.append(Item(attributes, code, name[1] if name else None))
    return found


def imports(code: str) -> list[str]:
    """`use a::{b, c::{self, d}};` as one `use` for each name, so that a name can be left out alone."""
    def flat(before: str, tree: str) -> list[str]:
        tree = tree.strip()
        if not tree.endswith("}"):
            return [before.removesuffix("::") if tree == "self" else before + tree]
        path, inside = tree[:-1].split("{", 1)
        parts, depth = [""], 0
        for letter in inside:
            depth += (letter == "{") - (letter == "}")
            if letter == "," and not depth:
                parts.append("")
            else:
                parts[-1] += letter
        return [name for part in parts if part.strip() for name in flat(before + path.strip(), part)]

    return [f"use {name};" for name in flat("", re.sub(r"^(?:pub )?use ", "", code).rstrip(";"))]


def needed(code: str, others: list[Item]) -> list[Item]:
    """Those of `others` that `code` names, that these name in turn, and the impls of the types and traits among them. A trait
    is also named by its methods."""
    words, kept = set(WORD.findall(code)), set()
    own = {item.name for item in others if item.name}
    names = [{item.name, *re.findall(r"\bfn (\w+)", item.code)} if re.match(r"(?:pub )?trait ", item.code) else {item.name} for item in others]
    while True:
        more = {index for index, item in enumerate(others) if index not in kept and (
            names[index] & words if item.name else own & words & set(WORD.findall(item.code.split("{")[0])))}
        if not more:
            return [others[index] for index in sorted(kept)]
        kept |= more
        for index in more:
            words |= names[index] - {None} | set(WORD.findall(others[index].attributes + others[index].code))


def tests(file: str, text: str) -> tuple[list[Test], int]:
    """The tests of a file as programs, and how many tests it has that aren't functions of the file itself: one in a
    macro counts once, however often the macro is used."""
    uses, others, chosen = [], [], []
    for item in items(text):
        code = re.sub(r"//[^\n]*", "", item.attributes)
        if re.match(r"(?:pub )?use ", item.code):
            uses += imports(item.code)
        elif "#[test]" in code:
            chosen.append((item, code))
        else:
            others.append(item)
    found = []
    for item, attributes in chosen:
        panics, message, attributes = expected(file, item.name, attributes)
        kept = attributes.replace("#[test]", "").strip()
        body = [other.attributes.strip() + "\n" + other.code for other in needed(item.code, others)] + [kept + "\n" + item.code]
        program = "\n".join(["extern crate alloc;", *uses, *body, f"fn main() {{ let () = {item.name}(); }}", ""])
        found.append(Test(file, item.name, program, panics, message))
    return found, len(re.findall(r"^\s*#\[test\]", text, re.M)) - len(found)


def run(command: list, seconds: int) -> tuple[int | None, str]:
    """The exit status, or None if it took too long, and what was written."""
    try:
        ran = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=seconds)
    except subprocess.TimeoutExpired:
        return None, "it took too long"
    return ran.returncode, ran.stderr + ran.stdout


def passes(test: Test, program: Path, panic: tuple[int, ...]) -> str:
    """Runs a program, and says what is wrong with how it ended: nothing if the test passes."""
    status, said = run([str(program)], 60)
    # Ours reports some panics of the library without a place. The place is left out, since it names a folder of this run.
    report = re.search(r"panicked(?: at [^\n]*:\d+:\d+:\n|: )(.*)", said)
    if status in panic and report:
        if not test.panics:
            return f"it panics: {report[1]}"
        return "" if test.message in report[1] else f"it panics with `{report[1]}`, and not with `{test.message}`"
    if status == 0 and not test.panics:
        return ""
    return "it took too long" if status is None else f"it ended with {status}" + (" and should panic" if test.panics else "")


def control(rustc: str, test: Test, folder: Path) -> tuple[Test, str]:
    """The test as rustc builds and passes it, without the imports that it doesn't use or can't have, and why it can't be used."""
    source, program = folder / "control.rs", folder / "control"
    command = [rustc, "--edition", "2024", "--error-format", "json", "-A", "warnings", "--force-warn", "unused_imports",
               "-o", str(program), str(source)]
    lines = test.program.split("\n")
    while True:
        source.write_text("\n".join(lines), encoding="utf-8", newline="\n")
        status, said = run(command, 120)
        notes = [json.loads(line) for line in said.splitlines() if line.startswith("{")]
        places = {span["line_start"] - 1 for note in notes for span in note["spans"] if span["is_primary"]}
        drop = {place for place in places if lines[place].startswith("use ")}
        if not drop:
            break
        lines = [line for number, line in enumerate(lines) if number not in drop]
    test = test._replace(program="\n".join(lines))
    if status is None:
        return test, f"rustc: {said}"
    if status:
        return test, next((note["message"] for note in notes if note["level"] == "error"), "rustc failed")
    return test, passes(test, program, RUST_PANIC)


def judge(given: argparse.Namespace, test: Test) -> Result:
    with tempfile.TemporaryDirectory(prefix="rust-tests-") as name:
        folder = Path(name)
        test, wrong = control(given.rustc, test, folder)
        if wrong:
            return Result(test, LEFT_OUT, wrong)
        source, program = folder / "test.rs", folder / "test"
        source.write_text(test.program, encoding="utf-8", newline="\n")
        built = [f"{library}={given.std}/{library}.rti" for library in LIBRARIES]
        status, said = run([given.rattle, "build", "--unproved", "--threads", "1", "--crate-name", "test", "--output", str(program), "--library-crates",
                            ",".join(LIBRARIES), *built, f"test={source},core,alloc,std"], 300)
        if status:
            error = re.search(r"^error(?:\[[\w-]+\])?: (.*)", said, re.M)
            if not error:
                stop(f"{test.file} {test.name}: the compiler failed without an error:\n{said[-2000:]}")
            return Result(test, NO_BUILD, error[1])
        if status is None:
            return Result(test, NO_BUILD, said)
        wrong = passes(test, program, RATTLE_PANIC)
        return Result(test, FAILS if wrong else PASSES, wrong)


def fetch(folder: Path, file: str) -> str:
    path = folder / VERSION / f"{file}.rs"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(SOURCE.format(version=VERSION, file=file), timeout=60) as answer:
            path.write_bytes(answer.read())
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != FILES[file]:
        stop(f"{path} isn't the file of Rust {VERSION}: its SHA-256 differs")
    return data.decode("utf-8")


def table(results: list[Result], inner: dict[str, int]) -> str:
    """The table: a row for each file, and what stops the tests that don't pass, the most frequent first."""
    verdicts = (PASSES, FAILS, NO_BUILD, LEFT_OUT)
    out = ["# The tests of Rust's library, run with ours", "", f"Written by `rust_tests.py` from the tests of Rust {VERSION}. Don't edit it.", "",
           "| File | Passes | Fails | Doesn't build | Left out |", "|---|---|---|---|---|"]
    total = collections.Counter()
    for file in inner:
        count = collections.Counter(result.verdict for result in results if result.test.file == file)
        count[LEFT_OUT] += inner[file]
        total += count
        out.append(f"| `{file}` | " + " | ".join(str(count[verdict]) for verdict in verdicts) + " |")
    out.append("| All | " + " | ".join(str(total[verdict]) for verdict in verdicts) + " |")
    out += ["", "Left out is what rustc refuses or doesn't pass as a program of its own, mostly for a nightly feature, and a test in a",
            "module or a macro. `rust_tests.txt` names each test that isn't counted as passing, but for those in a module or a macro.", "",
            "| Why it fails or doesn't build | Tests |", "|---|---|"]
    reasons = collections.Counter(result.reason for result in results if result.verdict in (FAILS, NO_BUILD))
    out += [f"| {reason.replace('|', chr(92) + '|')} | {count} |" for reason, count in sorted(reasons.items(), key=lambda pair: (-pair[1], pair[0]))]
    return "\n".join(out) + "\n"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("files", metavar="FILE", nargs="*", help="only these of FILES; the table is then printed and not written")
    parser.add_argument("--rustc", required=True)
    parser.add_argument("--rattle", required=True)
    parser.add_argument("--std", required=True)
    parser.add_argument("--tests", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--jobs", type=int, default=os.cpu_count())
    given = parser.parse_args(arguments)
    if unknown := set(given.files) - set(FILES):
        parser.error(f"not in FILES: {', '.join(sorted(unknown))}")
    said = run([given.rustc, "--version"], 60)[1]
    if not said.startswith(f"rustc {VERSION} "):
        parser.error(f"--rustc has to be Rust {VERSION}, and is {said.strip()}")
    chosen, inner = [], {}
    for file in given.files or FILES:
        found, inner[file] = tests(file, fetch(given.tests, file))
        chosen += found
    with concurrent.futures.ThreadPoolExecutor(given.jobs) as pool:
        results = list(pool.map(lambda test: judge(given, test), chosen))
    count = collections.Counter(result.verdict for result in results)
    print(f"{len(results)} tests: {dict(count)}; {sum(inner.values())} in a module or a macro")
    if not count[PASSES]:
        print("no test passes, so the run says nothing", file=sys.stderr)
        return 2
    lines = "".join(f"{result.test.file} {result.test.name} | {result.verdict} | {result.reason}\n" for result in results if result.verdict != PASSES)
    if given.files:
        print(table(results, inner) + "\n" + lines)
        return 0
    changed = False
    given.output.mkdir(parents=True, exist_ok=True)
    for name, text in (("RUST_TESTS.md", table(results, inner)), ("rust_tests.txt", lines)):
        path = given.output / name
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"{path} has changed")
            changed = True
    return int(changed)


if __name__ == "__main__":
    sys.exit(main())
