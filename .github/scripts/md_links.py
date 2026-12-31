"""Fail when a Markdown file links to a file or a heading in the repo that isn't there.

Checks relative links ([text](path), [text](path#heading) and [text](#heading)) in every
tracked .md file outside third_party/. Web links and mailto: are not checked, nor is a
place in a file that is not Markdown. Prints a GitHub error per broken link.

It also fails a link to an issue or pull request of Open Rattle's tracker
(github.com/openrattleorg/rattle/issues/N or pull/N): its numbers mean nothing in
ours. Point at an issue of rattle-foundation/rattle, or say the thing without a
link. The files in ALLOWED_ORIGIN may keep one, where they tell where the project came from.

Usage: md_links.py [FILE ...]   (no files: every tracked .md file)
"""
import functools
import html
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

from project_dir import PROJECT

ROOT = Path(__file__).resolve().parents[2]
# [text](target) or [text](target "title"); not images of web URLs, not code.
LINK = re.compile(r"(?<!\\)\[(?:[^\]\\]|\\.)*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
FOREIGN = re.compile(r"github\.com/openrattleorg/rattle/(?:issues|pull)/\d+")
ALLOWED_ORIGIN = ("README.md", "GOVERNANCE.md", "SECURITY.md", PROJECT + "/SYNC.md")
SKIP = ("http://", "https://", "mailto:", "ftp://")
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
HTML_ID = re.compile(r"<[^>]*\b(?:id|name)=[\"']([^\"']+)")


def tracked_markdown():
    out = subprocess.run(["git", "ls-files", "-z", "*.md"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p and "third_party/" not in p]


def prose(text):
    """Yield (line number, line) for each line of `text` that is not in a fenced block of code."""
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
        yield n, line


def anchors(text):
    """What a link into the Markdown file `text` can name after its #: each heading, as GitHub names it, and HTML ids.
    A heading in a quote, a list or HTML, and an underlined one of two lines, are not read: link to another place."""
    names, above = {"top"}, ""
    seen = {}
    for _, line in prose(text):
        names.update(name.lower() for name in HTML_ID.findall(line))
        found = HEADING.match(line)
        title = found[1] if found else above if above.strip() and UNDERLINE.match(line) else ""
        above = line
        if not title:
            continue
        code = []  # inline code stands as it is: `Vec<T>` holds no tag and `__init__` no emphasis
        title = re.sub(r"(`+)(.+?)(?<!`)\1(?!`)", lambda m: code.append(m[2]) or "\0%d\0" % (len(code) - 1), title)
        title = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", lambda m: "" if m[0][0] == "!" else m[1], title)  # of a link, its text
        title = html.unescape(re.sub(r"(?<!\w)(_+)(.+?)\1(?!\w)", r"\2", re.sub(r"<[^>]+>", "", title)))
        title = re.sub("\0(\\d+)\0", lambda m: code[int(m[1])], title).strip().lower()
        name = re.sub(r"[^\w\- ]", "", title).replace(" ", "-")
        names.add(name if name not in seen else "%s-%d" % (name, seen[name]))
        seen[name] = seen.get(name, 0) + 1
    return names


@functools.lru_cache(maxsize=None)
def anchors_of(file):
    return anchors(file.read_text(encoding="utf-8"))


def broken(rel, text):
    """Yield (line number, target) for each relative link whose file, or whose heading in a Markdown file, is missing."""
    base = (ROOT / rel).parent
    for n, line in prose(text):
        line = re.sub(r"`[^`]*`", "", line)  # inline code is not a link
        for target in LINK.findall(line):
            if target.startswith(SKIP):
                continue
            path, _, heading = target.partition("#")
            path = path.split("?", 1)[0]
            where = ROOT / path.lstrip("/") if path.startswith("/") else base / path
            if path and not where.exists():
                yield n, target
            elif heading and (not path or where.suffix == ".md"):
                if unquote(heading).lower() not in (anchors_of(where) if path else anchors(text)):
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
