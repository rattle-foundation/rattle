# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The one page that shows who is working on what: an issue whose text the bot keeps up to date.

It is made again after each command and by the scheduled run, from the lists of open issues and open
pull requests alone, so it costs a handful of requests however many tasks are held. The bot makes the
issue if there is none, finds it by its author, its title and a hidden marker, and writes only when
something changed. It has the label `tracking`, so nobody can claim it.
"""
import free
import rules

TITLE = "Who is working on what, right now"
MARKER = "<!-- tasks:board -->"
MAX_HELD, MAX_PRS, MAX_FREE, MAX_EASY = 150, 60, 12, 6
MAX_BODY = 60000          # GitHub takes 65,536 characters

INTRO = f"""{MARKER}
This page is written by a bot, after each command and every half hour. Nobody reads comments here.

**To take a task,** open its issue and comment `/claim`. The bot gives it to you if it is free, and warns you when somebody works on the same files. `/release` gives it back. If somebody has it, `/join` and the part you take puts you on it too. After 7 quiet days you get a reminder, 3 days later it is free again. [All commands]({{docs}})
"""


def cell(text, limit=90):
    """One table cell: a line of a stranger's text that can do nothing."""
    return rules.defang(text, limit).replace("\\", "\\\\").replace("|", "\\|")


def person(login):
    return f"[{cell(login, 40)}](https://github.com/{login})"


def row(*cells):
    return "| " + " | ".join(cells) + " |"


def table(head, rows, most):
    out = [row(*head), row(*["---"] * len(head))] + rows[:most]
    if len(rows) > most:
        out += ["", f"and {len(rows) - most} more."]
    return out


def task_lines(tasks):
    return [f"- #{v['number']} ({v['size'] or 'no size'}{', ' + ', '.join(v['area']) if v['area'] else ''})" for v in tasks]


def render(issues, prs, cfg, now, client):
    """The whole text of the page. `issues` and `prs` are what GitHub lists as open."""
    covered = free.pr_covers(prs, cfg, now, client.repo)
    held = [v for v in (free.view(r, cfg) for r in issues) if not v["is_pr"] and v["state"] == "open" and v["assignees"] and not v["tracking"]]
    held.sort(key=lambda v: (v["after_core"], -int("".join(ch for ch in (v["updated"] or "") if ch.isdigit()) or 0), v["number"]))
    out = [INTRO.replace("{docs}", f"https://github.com/{client.repo}/blob/main/docs/tasks.md").rstrip()]

    def rows(vs):
        return [row(f"#{v['number']}", cell(v["title"]), ", ".join(person(a) for a in v["assignees"][:5]),
                    ", ".join(f"#{p}" for p in covered.get(v["number"], [])[:3]) or "", (v["updated"] or "")[:10]) for v in vs]

    head = ("Task", "What", "Who", "Pull request", "Last change")
    core, later = [v for v in held if not v["after_core"]], [v for v in held if v["after_core"]]
    out += ["", f"## Being worked on: {len(held)}"]
    if core:
        out += ["", "**The core: compiler, language, proofs, library, tools**", ""] + table(head, rows(core), MAX_HELD)
    if later:
        out += ["", "**After the core: web, user interfaces, cloud, GPU**", ""] + table(head, rows(later), MAX_HELD)
    if not held:
        out += ["", "Nothing at the moment. Be the first."]

    mine = [p for p in prs if p.get("state") == "open" and p["user"].get("type") != "Bot"]
    mine.sort(key=lambda p: (bool(p.get("draft")), -p["number"]))
    out += ["", f"## Open pull requests: {len(mine)}"]
    if mine:
        prow = [row(f"#{p['number']}", cell(p["title"]), person(p["user"]["login"]), "draft" if p.get("draft") else "ready for review",
                    (p.get("updated_at") or "")[:10]) for p in mine]
        out += [""] + table(("Pull request", "What", "Who", "State", "Last change"), prow, MAX_PRS)
    else:
        out += ["", "None."]

    easy = free.free_tasks(client, cfg, now, newcomer=True, issues=issues, prs=prs, limit=MAX_EASY)
    easy = [v for v in easy if v["good_first"] or v["size"] == "small"]
    rest = free.free_tasks(client, cfg, now, issues=issues, prs=prs, limit=MAX_FREE, exclude={v["number"] for v in easy})
    out += ["", "## Free to take"]
    if easy:
        out += ["", "**Good to start with**", ""] + task_lines(easy)
    if rest:
        out += ["", "**Next in line**", ""] + task_lines(rest)
    if not easy and not rest:
        out += ["", "All tasks are taken or blocked. A new idea is welcome as an issue."]
    out += ["", "The whole list: `python3 tools/tasks/free.py`."]
    text = "\n".join(out) + "\n"
    return text if len(text) <= MAX_BODY else text[:MAX_BODY].rsplit("\n", 1)[0] + "\n\nThe page is cut here: it is too long for one issue.\n"


def find(issues, cfg):
    """The page among the open issues, the oldest one if there should be two."""
    hits = [r for r in issues if r["title"] == TITLE and "pull_request" not in r and (r.get("body") or "").startswith(MARKER)
            and r["user"]["login"] == cfg["bot_login"]]
    return min(hits, key=lambda r: r["number"]) if hits else None


def refresh(client, cfg, now):
    """Bring the page up to date. Returns "made", "changed" or "same"."""
    issues, prs = client.paged("/issues", state="open"), client.paged("/pulls", state="open")
    page = find(issues, cfg)
    text = render(issues, prs, cfg, now, client)
    if page is None:
        client.post("/issues", {"title": TITLE, "body": text, "labels": [cfg["tracking_labels"][0]]})
        return "made"
    if (page.get("body") or "").replace("\r\n", "\n").strip() == text.strip():
        return "same"
    client.patch(f"/issues/{page['number']}", {"body": text})
    return "changed"
