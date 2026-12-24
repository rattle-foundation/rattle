"""Fail when a Markdown file links to a file in the repo that isn't there.

Checks relative links ([text](path) and [text](path#anchor)) in every
tracked .md file outside third_party/. Web links, mailto: and in-page
#anchors are not checked. Prints a GitHub error per broken link.

It also fails a link to an issue or pull request of Open Rattle's tracker
(github.com/openrattleorg/rattle/issues/N or pull/N): its numbers mean nothing in
ours. Point at an issue of rattle-foundation/rattle, or say the thing without a
link. The files in ALLOWED_ORIGIN may keep one, where they tell where the project came from.

Usage: md_links.py [FILE ...]   (no files: every tracked .md file)
"""
import re
import subprocess
import sys
from pathlib import Path

from project_dir import PROJECT

ROOT = Path(__file__).resolve().parents[2]
# [text](target) or [text](target "title"); not images of web URLs, not code.
LINK = re.compile(r"(?<!\\)\[(?:[^\]\\]|\\.)*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
FOREIGN = re.compile(r"github\.com/openrattleorg/rattle/(?:issues|pull)/\d+")
ALLOWED_ORIGIN = ("README.md", "GOVERNANCE.md", "SECURITY.md", PROJECT + "/SYNC.md")
SKIP = ("http://", "https://", "mailto:", "#", "ftp://")


def tracked_markdown():
    out = subprocess.run(["git", "ls-files", "-z", "*.md"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p and "third_party/" not in p]


def broken(rel, text):
    """Yield (line number, target) for each relative link whose file is missing."""
    base = (ROOT / rel).parent
    opener = ""
    for n, line in enumerate(text.splitlines(), 1):
        fence = FENCE.match(line)
        if opener:
            if fence:
                marker, tail = fence.groups()
                if marker[0] == opener[0] and len(marker) >= len(opener) and not tail.strip(" \t"):
                    opener = ""
            continue
        if fence:
            marker, tail = fence.groups()
            if marker[0] == "~" or "`" not in tail:
                opener = marker
                continue
        line = re.sub(r"`[^`]*`", "", line)  # inline code is not a link
        for target in LINK.findall(line):
            if target.startswith(SKIP):
                continue
            path = target.split("#", 1)[0].split("?", 1)[0]
            if not path:
                continue
            where = ROOT / path.lstrip("/") if path.startswith("/") else base / path
            if not where.exists():
                yield n, target


def foreign(rel, text):
    """Yield (line number, url) for each link to an issue or pull request of another tracker."""
    if rel in ALLOWED_ORIGIN:
        return
    for n, line in enumerate(text.splitlines(), 1):
        for url in FOREIGN.findall(line):
            yield n, url


def main(argv):
    if argv in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    for rel in argv:
        if not (ROOT / rel).is_file():
            print(f"md_links.py: not a file: {rel}", file=sys.stderr)
            return 2
    files = argv or tracked_markdown()
    bad = 0
    for rel in files:
        for n, target in broken(rel, (ROOT / rel).read_text(encoding="utf-8")):
            print(f"::error file={rel},line={n}::broken link to {target}")
            bad += 1
        for n, url in foreign(rel, (ROOT / rel).read_text(encoding="utf-8")):
            print(f"::error file={rel},line={n}::link to {url}, a number of another project's tracker; use an issue of rattle-foundation/rattle or none")
            bad += 1
    print(f"md-links: {len(files)} files, {bad} broken links")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
