#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Planted bugs in the task system: each must be caught by a test, or the tests have a blind spot.

    python3 -B tools/tasks/controls.py            # run every control
    python3 -B tools/tasks/controls.py --list     # name them

Each control is (file, exact text, replacement, test module, the tests that must fail), in the way of
tools/ci/controls.py. The text must occur exactly once in the file, so a control whose context moved
is an error and never a silent pass. The bug is planted in a copy of the files in a temporary folder
and the module's tests run there. The control is caught when every named test fails and nothing
errors. Each bug is a plausible regression: a refusal that stops refusing, a trust check that
trusts, a replay that answers twice.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[2]
T = "tools/tasks/"
WF = ".github/workflows/tasks.yml"

CONTROLS = [
    # --- bot.py: done commands are not read again, and a pull request does not get past a blocker
    (T + "bot.py", "            if done_at and made < done_at - SETTLE and", "            if False and",
     "test_bot", "test_commands_that_were_done_are_not_asked_about_again_and_again"),
    (T + "bot.py", ' and c.get("updated_at") == c["created_at"]:\n                continue', ':\n                continue',
     "test_bot", "test_an_old_comment_that_an_edit_made_a_command_is_still_done"),
    (T + "bot.py", '            if v["has_blockers"] and free.blockers(self.c, n):\n                return                           # `/claim` refuses', '            if False:\n                return                           # `/claim` refuses',
     "test_bot", "test_a_pull_request_does_not_take_a_task_that_waits_for_another"),
    # --- rules.py: what a command, a file list and the hidden state are
    (T + "rules.py", "    elif MANGLED.match(first):", "    elif False:",
     "test_rules", "test_git_bash_turns_the_slash_into_a_windows_path"),
    (T + "rules.py", "    elif RUSTBOT.match(first):", "    elif False:",
     "test_rules", "test_rustbot_spellings_are_understood"),
    (T + "rules.py", '    first, _, rest = text.partition("\\n")', '    first, rest = text.replace("\\n", " "), ""',
     "test_rules", "test_only_the_first_line_counts"),
    (T + "rules.py", '    if not isinstance(s.get("lease"), int) or not 1 <= s["lease"] <= 365:', "    if False:",
     "test_rules", "test_a_holder_without_a_good_time_or_lease_is_refused"),
    (T + "rules.py", '        return ("remind" if now >= due else "ok")', '        return ("remind" if now > due else "ok")',
     "test_rules", "test_quiet_for_the_lease_then_a_reminder_then_free"),
    (T + "rules.py", "    if reminded and last > reminded:", "    if False:",
     "test_rules", "test_a_sign_of_life_restarts_the_lease_and_spends_the_reminder"),
    (T + "rules.py", "    lines = strip_html_comments((body", "    lines = ((body",
     "test_rules", "test_the_placeholder_in_an_html_comment_is_not_a_file"),
    (T + "rules.py", '    if a == b or b.startswith(a + "/") or a.startswith(b + "/"):', "    if a == b:",
     "test_rules", "test_overlap_is_a_folder_a_file_or_a_glob"),
    (T + "rules.py", '    t = re.sub(r"@(?=[A-Za-z0-9_])", "@" + ZWSP, t)', "    t = t",
     "test_rules", "test_a_mention_a_reference_and_a_link_are_defused"),
    (T + "rules.py", "        if m.group(1) and (repo is None or m.group(1).lower() != repo.lower()):", "        if False:",
     "test_rules", "test_which_issues_a_pull_request_promises_to_close"),
    (T + "rules.py", "        if len(parts) > cfg[\"split_max\"]:", "        if len(parts) > 10 ** 6:",
     "test_rules", "test_bad_lists_say_what_is_wrong"),
    # --- bot.py: who wins, who is believed, what is never done twice
    (T + "bot.py", 'for c in sorted(comments, key=lambda c: c["id"]):\n            if self.is_bot(c.get("user")) or', 'for c in sorted(comments, key=lambda c: -c["id"]):\n            if self.is_bot(c.get("user")) or',
     "test_bot", "test_two_claims_in_the_same_second_have_one_winner_whatever_order_the_runs_start_in"),
    (T + "bot.py", '        return u.get("login") == self.cfg["bot_login"] and u.get("type") == "Bot"', "        return True",
     "test_bot", "test_a_human_cannot_forge_the_hidden_state"),
    (T + "bot.py", '        if "pull_request" in issue or self.is_bot(comment.get("user")) or', '        if "pull_request" in issue or',
     "test_bot", "test_bots_are_ignored_and_the_bot_cannot_answer_itself"),
    (T + "bot.py", "        if len(mine) >= allowed:\n            raise", "        if len(mine) > allowed:\n            raise",
     "test_bot", "test_a_newcomer_holds_one_task_then_more_after_merged_pull_requests"),
    (T + "bot.py", "        if holder:\n            if state and state.get(\"holder\") == holder and not rules.team(state) and self.free_on", "        if False:\n            if state and state.get(\"holder\") == holder and not rules.team(state) and self.free_on",
     "test_bot", ("test_a_taken_task_says_who_has_it_until_when_and_what_is_free", "test_two_claims_in_the_same_second_have_one_winner_whatever_order_the_runs_start_in")),
    (T + "bot.py", '        return [r["content"] for r in reactions if (r.get("user") or {}).get("login") == self.cfg["bot_login"]]', "        return []",
     "test_bot", "test_a_run_for_a_comment_that_was_done_does_nothing_again"),
    (T + "bot.py", '        if any(self.by_bot(c) and marker in c.get("body", "") for c in comments):\n            return\n        self.c.post(f"/issues/{n}/comments", {"body": f"{text}',
     '        if False:\n            return\n        self.c.post(f"/issues/{n}/comments", {"body": f"{text}',
     "test_bot", "test_a_failed_reaction_is_retried_by_the_sweep_without_a_second_answer"),
    (T + "bot.py", '        if who not in done:', "        if False:",
     "test_bot", "test_a_person_who_cannot_be_assigned_gets_an_answer_and_no_claim"),
    (T + "bot.py", '            if p["user"]["login"] == holder and (says or p["number"] == linked):', '            if False:',
     "test_bot", "test_a_push_to_the_linked_pull_request_counts"),
    (T + "bot.py", '                 if (c.get("user") or {}).get("login") == holder and not self.by_bot(c)]', '                 if (c.get("user") or {}).get("login") == "nobody" and not self.by_bot(c)]',
     "test_bot", "test_a_comment_of_the_holder_restarts_the_lease"),
    (T + "bot.py", '        if any(self.by_bot(c) and marker in c.get("body", "") for c in self.comments(pr["number"])):', "        if False:",
     "test_bot", "test_a_pull_request_for_a_task_somebody_else_holds_gets_one_friendly_comment"),
    (T + "bot.py", "            s = have.get(i)\n", "            s = None\n",
     "test_bot", "test_an_error_in_the_middle_leaves_the_parts_that_exist_and_the_next_run_finishes_it"),
    (T + "bot.py", "        if total + len(parts) > 100:", "        if total + len(parts) > 10 ** 6:",
     "test_bot", "test_more_than_a_hundred_sub_issues_is_refused"),
    (T + "bot.py", '        if not cmd or cmd.name != "split" or rules.digest(cmd.rest) != m.group(3):', '        if not cmd or cmd.name != "split":',
     "test_bot", "test_a_list_edited_after_the_member_was_asked_is_not_confirmed"),
    (T + "bot.py", "        if holder != who and not member:", "        if False:",
     "test_bot", "test_somebody_else_cannot_release_but_a_member_can"),
    (T + "bot.py", "        if not member and not (leads and helper):\n            raise Refusal(f\"@{who} only a member can give", "        if False:\n            raise Refusal(f\"@{who} only a member can give",
     "test_bot", "test_a_non_member_cannot_assign"),
    (T + "bot.py", '        if self.cfg["claim_label"] not in v["labels"]:\n            self.c.post', '        if False:\n            self.c.post',
     "test_bot", "test_a_label_taken_off_by_hand_comes_back"),
    (T + "bot.py", '        if not state and self.cfg["claim_label"] not in v["labels"]:', "        if False:",
     "test_bot", "test_somebody_assigned_by_hand_is_left_alone_and_keeps_the_task"),
    (T + "bot.py", '            if v["claimed"] or (state and state.get("holder")):', "            if False:",
     "test_bot", "test_somebody_taken_off_by_hand_frees_the_task"),
    (T + "bot.py", '            if self.is_bot(pr["user"]):\n                continue', "            if False:\n                continue",
     "test_bot", "test_a_bot_pull_request_is_ignored"),
    # --- what a stranger could do
    (T + "bot.py", '        if origin is c and not (member or self.merged(who) >= ', '        if origin is c and not (member or holder == who or self.merged(who) >= ',
     "test_bot", "test_a_holder_without_a_merged_pull_request_cannot_make_issues_in_bulk"),
    (T + "bot.py", '            if self.over_limit(author, n, pr.get("author_association") in MEMBERS):', "            if False:",
     "test_bot", "test_pull_requests_do_not_go_round_the_limit_of_claims"),
    (T + "bot.py", "            if e.status in (404, 410):\n                raise Refusal(f\"@{who} `after:", "            if False:\n                raise Refusal(f\"@{who} `after:",
     "test_bot", "test_a_split_that_waits_for_an_issue_that_does_not_exist_gets_an_answer_and_makes_nothing"),
    (T + "rules.py", "`after: {defang(tok, 40)}`", "`after: {tok}`", "test_bot", "test_the_answer_to_a_bad_list_mentions_nobody"),
    (T + "rules.py", "#(\\d{1,9})(?!\\d)", "#(\\d+)", "test_bot", "test_a_number_that_is_no_number_does_not_stop_the_run"),
    (T + "rules.py", '        line = " ".join(line.split())        #', "        pass        #", "test_rules", "test_no_text_of_a_stranger_takes_long_to_read"),
    # --- a team: one holder who leads, helpers with a part and a lease of their own
    (T + "bot.py", '            if len(rules.team(state)) >= self.cfg["team_helpers"]:', "            if False:",
     "test_bot", "test_a_team_has_a_most"),
    (T + "bot.py", "            if len(helps) >= allowed:", "            if False:",
     "test_bot", "test_helping_is_not_holding_and_has_a_limit_of_its_own"),
    (T + "bot.py", "        if len(mine) >= allowed:\n            mine = [", "        if False:\n            mine = [",
     "test_bot", "test_helping_is_not_holding_and_has_a_limit_of_its_own"),
    (T + "bot.py", "        if self.holder_of(v, state) != who and not member:", "        if False:",
     "test_bot", "test_only_the_holder_or_a_member_removes_a_helper"),
    (T + "bot.py", "        if not member and not (leads and helper):", "        if not member and not (leads or helper):",
     "test_bot", "test_the_holder_passes_the_lead_to_a_helper_and_to_nobody_else"),
    (T + "bot.py", "        if holder == who and helpers:", "        if False:",
     "test_bot", "test_the_first_helper_leads_when_the_holder_releases"),
    (T + "bot.py", '            if state and state.get("passed") == c["id"]:', "            if False:",
     "test_bot", ("test_a_release_that_stopped_halfway_does_not_free_the_task_of_the_next_one", "test_passing_the_lead_twice_is_no_refusal",
                  "test_what_was_done_before_the_reaction_failed_is_not_refused_by_the_next_run")),
    (T + "bot.py", "{**rules.without(state, who), **self.passed(cid)}", "rules.without(state, who)",
     "test_bot", "test_what_was_done_before_the_reaction_failed_is_not_refused_by_the_next_run"),
    (T + "bot.py", "{**rules.FREE_STATE, **self.passed(cid)}", "rules.FREE_STATE",
     "test_bot", "test_what_was_done_before_the_reaction_failed_is_not_refused_by_the_next_run"),
    (T + "bot.py", '            if state and state.get("holder") and (state["holder"] == who or member):', "            if False:",
     "test_bot", "test_an_interrupted_release_of_a_lone_holder_finishes_on_retry"),
    (T + "bot.py", '        self.write_state(n, comments, {**rules.FREE_STATE, **self.passed(cid)})\n        self.remove_claim_label(n)',
     '        self.remove_claim_label(n)\n        self.write_state(n, comments, {**rules.FREE_STATE, **self.passed(cid)})',
     "test_bot", "test_the_sweep_can_finish_a_release_after_the_command_ages_out"),
    (T + "bot.py", 'not state["holder"] and not raw["assignees"] and', 'not state["holder"] and',
     "test_bot", "test_a_retried_release_leaves_the_next_assignees_label_alone"),
    (T + "bot.py", '                if state and state.get("holder") and self.may_wait(self.candidates(comments)):', '                if False:',
     "test_bot", "test_a_release_interrupted_in_the_sweep_is_not_mistaken_for_a_manual_removal"),
    (T + "bot.py", "            self.reply(n, cid, text, comments)\n", "            pass\n",
     "test_bot", "test_the_next_one_hears_that_they_lead_even_if_the_run_stopped"),
    (T + "bot.py", '        if holder != who and state and state.get("holder") == who:', "        if False:",
     "test_bot", "test_a_release_or_leave_that_stopped_before_the_status_is_finished"),
    (T + "bot.py", "helper or target, leads and bool(helper),", "helper or target, leads,",
     "test_bot", "test_a_member_who_leads_and_gives_the_task_to_somebody_outside_the_team_leaves"),
    (T + "bot.py", "            elif rules.team(state):              #", "            elif False:              #",
     "test_bot", "test_a_helper_who_leads_by_hand_and_claims_keeps_the_team"),
    (T + "rules.py", "    if len(files) > MAX_FILES:\n        return None, [], f\"name at most", "    if False:\n        return None, [], f\"name at most",
     "test_bot", "test_too_many_paths_are_refused_and_not_cut_off"),
    (T + "bot.py", '        if not rules.entry(state, who):\n            raise Refusal(f"@{who} you are not on', '        if not rules.entry(state, who):\n            return self.do_release(raw, comments, c, cmd, member)\n            raise Refusal(f"@{who} you are not on',
     "test_bot", "test_leave_by_a_member_who_is_not_on_the_task_frees_nothing"),
    (T + "bot.py", '        if step == "free" and rules.team(state):', "        if False:",
     "test_bot", "test_a_quiet_holder_is_followed_by_the_helper_who_is_there"),
    (T + "bot.py", "            state = self.helper_lease(n, comments, state, h, files)", "            pass",
     "test_bot", ("test_a_quiet_helper_loses_only_the_part", "test_a_whole_team_that_is_quiet_frees_the_task")),
    (T + "bot.py", " or n in rules.part_of(text, self.c.repo)\n", "\n",
     "test_bot", "test_a_push_to_any_pull_request_for_the_part_counts"),
    (T + "bot.py", "        if not fixes:\n            return\n", "",
     "test_bot", "test_part_of_in_a_pull_request_is_news_of_the_helper_and_closes_nothing"),
    (T + "bot.py", 'if mine and mine.get("pr") not in [p["number"] for p in self.prs()]:', 'if mine and mine.get("pr") != pr["number"]:',
     "test_bot", "test_two_pull_requests_of_one_helper_do_not_take_turns_in_the_list"),
    (T + "bot.py", "            for who in gone:", "            for who in []:",
     "test_bot", "test_a_helper_taken_off_by_hand_is_gone_from_the_list"),
    (T + "bot.py", 'takes: {rules.defang(part)}.', 'takes: {part}.',
     "test_bot", "test_the_words_of_a_helper_can_do_nothing"),
    (T + "rules.py", '        return None, [], "say which part you take, so that nobody does it twice"', '        return "", [], None',
     "test_bot", "test_a_part_must_be_named_and_the_answer_lists_the_parts_that_are_taken"),
    (WF, "       startsWith(github.event.comment.body, '/join') ||\n", "",
     "test_tools", "test_the_comment_job_ignores_bots_and_pull_requests_and_only_wakes_for_commands"),
    # --- alike.py: a hint on what looks like an open one, and only there
    (T + "alike.py", "    return sorted(((s, o) for s, o in found if s >= least)", "    return sorted(((s, o) for s, o in found if s >= 0)",
     "test_bot", "test_an_unlike_an_old_and_a_named_issue_get_no_hint"),
    (T + "alike.py", ' if not names(item, o["number"]) and not names(o, item["number"])]', "]",
     "test_bot", "test_an_unlike_an_old_and_a_named_issue_get_no_hint"),
    (T + "alike.py", "    a, b = set(mine) - set(common), set(theirs) - set(common)", "    a, b = set(mine), set(theirs)",
     "test_bot", "test_a_little_alike_counts_only_with_the_same_files"),
    (T + "bot.py", 'if o["number"] < n and not parts & set(rules.part_of(rules.said(o), self.c.repo))]', 'if o["number"] < n]',
     "test_bot", "test_two_parts_of_one_task_are_alike_on_purpose"),
    (T + "bot.py", "parts = set(rules.part_of(rules.said(item), self.c.repo))", 'parts = set(rules.part_of(item.get("body"), self.c.repo))',
     "test_bot", "test_two_parts_of_one_task_are_alike_on_purpose"),
    (T + "bot.py", 'fresh = [i for i in items if i["created_at"] >= since]', "fresh = items",
     "test_bot", "test_an_unlike_an_old_and_a_named_issue_get_no_hint"),
    (T + "bot.py", 'or s >= cfg["issues_of_one_author"]]', "or True]",
     "test_bot", "test_a_row_of_issues_by_one_person_is_no_duplicate_but_the_same_one_twice_is"),
    (T + "bot.py", 'if o["user"]["login"] != item["user"]["login"] and (s >=', "if (s >=",
     "test_bot", "test_the_same_work_in_two_pull_requests_gets_a_hint_on_the_newer_one"),
    (T + "bot.py", "        if not found or any(self.by_bot(c) and marker in", "        if not found or False and any(self.by_bot(c) and marker in",
     "test_bot", "test_a_new_issue_like_an_open_one_gets_one_hint"),
    (T + "bot.py", "({rules.defang(o['title'], 60)})", "({o['title']})",
     "test_bot", "test_the_title_of_the_other_one_can_do_nothing_in_the_hint"),
    # --- board.py: the page that shows who is working on what
    (T + "board.py", '.replace("|", "\\\\|")', "", "test_board", "test_a_strangers_title_can_do_nothing_on_the_page"),
    (T + "board.py", '            and r["user"]["login"] == cfg["bot_login"]]', "            ]",
     "test_board", "test_a_page_that_somebody_else_wrote_is_not_taken_for_ours"),
    (T + "board.py", '    if (page.get("body") or "").replace("\\r\\n", "\\n").strip() == text.strip():', "    if False:",
     "test_board", "test_the_page_is_made_once_and_then_written_only_when_something_changed"),
    (T + "board.py", ', exclude={v["number"] for v in easy})', ")", "test_board", "test_free_tasks_are_offered_and_taken_ones_and_tracking_issues_are_not"),
    (T + "run.py", '    b.attempt("the page", board.refresh, client, b.cfg, b.now())\n', "",
     "test_board", "test_both_runs_of_the_workflow_keep_the_page_and_a_failure_there_does_not_undo_a_claim"),
    # --- free.py and api.py
    (T + "free.py", '        elif b.get("state_reason") == "not_planned":', "        elif False:",
     "test_tools", "test_a_blocker_closed_as_not_planned_still_blocks_and_a_completed_one_does_not"),
    (T + "free.py", '        if quiet > cfg["pr_quiet_days"]:', "        if False:",
     "test_tools", "test_a_long_dead_pull_request_no_longer_covers_a_task"),
    (T + "api.py", "            if len(chunk) < PAGE:", "            if True:",
     "test_tools", "test_paging_follows_pages_until_a_short_one"),
    (T + "api.py", '        if self.readonly and method != "GET":', "        if False:",
     "test_tools", "test_the_tool_never_writes"),
    (T + "run.py", "    b = bot.Bot(client, now=now)", "    b = bot.Bot(client)",
     "test_board", "test_both_runs_of_the_workflow_keep_the_page_and_a_failure_there_does_not_undo_a_claim"),
    (T + "run.py", "    b = bot.Bot(client, now=now)", "    b = bot.Bot(client)",
     "test_tools", "test_the_log_never_repeats_what_a_stranger_wrote"),
    (T + "run.py", '    return 1 if b.errors else 0', "    return 0",
     "test_tools", "test_an_event_file_is_read_and_a_failure_is_a_red_run"),
    # --- the workflow
    (WF, "        run: python3 -B tools/tasks/run.py event", "        run: echo \"${{ github.event.comment.body }}\" | python3 -B tools/tasks/run.py event",
     "test_tools", "test_no_run_script_reads_a_github_expression"),
    (WF, "      github.event.comment.user.type != 'Bot' &&\n", "",
     "test_tools", "test_the_comment_job_ignores_bots_and_pull_requests_and_only_wakes_for_commands"),
    (WF, "      !github.event.issue.pull_request &&\n", "",
     "test_tools", "test_the_comment_job_ignores_bots_and_pull_requests_and_only_wakes_for_commands"),
    (WF, "  workflow_dispatch:\n\npermissions: {}", "  workflow_dispatch:\n  pull_request_target:\n\npermissions: {}",
     "test_tools", "test_permissions_are_minimal"),
    (WF, "      github.event_name != 'issue_comment' &&\n      github.ref == format('refs/heads/{0}', github.event.repository.default_branch)", "      github.event_name != 'issue_comment'",
     "test_tools", "test_the_scheduled_run_only_runs_from_the_default_branch"),
    ('tools/tasks/rules.py', '    t = t.replace("\\\\", "\\\\" + ZWSP)  # GH\\-12 is GH-12 in Markdown\n', '', 'test_rules', 'test_other_spellings_of_a_link_or_a_mention_are_defused'),
    ('tools/tasks/rules.py', '    t = re.sub(r"(?ai)(?<![0-9a-z])[0-9a-f]{7,}", lambda m: ZWSP.join(re.findall(".{1,6}", m[0])), t)\n', '', 'test_rules', 'test_other_spellings_of_a_link_or_a_mention_are_defused'),
    ('tools/tasks/rules.py', '    t = re.sub(r"(?ai)(#|(?<![a-z0-9])GH-)(?=[0-9])", r"\\1" + ZWSP, t)\n', '    t = re.sub(r"#(?=\\d)", "#" + ZWSP, t)\n', 'test_rules', 'test_other_spellings_of_a_link_or_a_mention_are_defused'),
    ('tools/tasks/rules.py', '    t = re.sub(r"\\](?=[(\\[])", "]" + ZWSP, t)  # [text](url) and [text][name]\n', '', 'test_rules', 'test_a_link_to_another_site_is_defused'),
    ('tools/tasks/rules.py', '    t = re.sub(r"(?i)(:(?=//)|www(?=\\.))", r"\\1" + ZWSP, t)  # an address that GitHub makes a link\n', '', 'test_rules', ('test_a_link_to_another_site_is_defused', 'test_other_spellings_of_a_link_or_a_mention_are_defused')),
    ('tools/tasks/rules.py', '    if markdown:\n        t = t.replace("&", "&amp;")', '    if True:\n        t = t.replace("&", "&amp;")', 'test_rules', 'test_other_spellings_of_a_link_or_a_mention_are_defused'),
    ('tools/tasks/rules.py', '    raw = raw.replace(ZWSP, "").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")\n', '', 'test_rules', 'test_other_spellings_of_a_link_or_a_mention_are_defused'),
]

COPY = [T.rstrip("/"), WF] + [p for p in ["tools/ci/workflow_rules.py"] if (ROOT / p).exists()]
RESULT = re.compile(r"^(FAIL|ERROR): (\w+) \(", re.M)


def apply(base, rel, old, new):
    path = base / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"task-controls: the text of a control on {rel} occurs {text.count(old)} times, not once; repair the control\n{old[:80]!r}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def run(control):
    rel, old, new, module, test = control
    with tempfile.TemporaryDirectory(prefix="task-controls-") as tmp:
        base = pathlib.Path(tmp)
        for item in COPY:
            src = ROOT / item
            dst = base / item
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(src, dst)
        apply(base, rel, old, new)
        out = subprocess.run([sys.executable, "-B", "-m", "unittest", module], cwd=base / "tools" / "tasks",
                             capture_output=True, text=True, timeout=600)
    found = RESULT.findall(out.stderr)
    fails = {name for what, name in found if what == "FAIL"}
    errors = {name for what, name in found if what == "ERROR"}
    if out.returncode != 0 and not found:
        errors = {"(the module did not run: " + (out.stderr.strip().splitlines() or ["?"])[-1] + ")"}
    return fails, errors


def names(test):
    return "+".join(test) if isinstance(test, tuple) else test


def main(argv):
    if "--list" in argv:
        for rel, _, _, module, test in CONTROLS:
            print(f"{rel}: {module}.{names(test)}")
        return 0
    bad = 0
    # Each control runs in a copy of its own; the report keeps the order of the list.
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for control, (fails, errors) in zip(CONTROLS, pool.map(run, CONTROLS)):
            rel, _, _, module, test = control
            want = set(test) if isinstance(test, tuple) else {test}
            if want <= fails | errors and not any(e.startswith('(the module') for e in errors):
                print(f"caught  {module}.{names(test)}")
                continue
            bad += 1
            why = "no test failed" if not fails and not errors else f"failed {sorted(fails)}, errored {sorted(errors)}"
            print(f"MISSED  {module}.{names(test)} ({rel}): {why}")
    print(f"task-controls: {len(CONTROLS) - bad} of {len(CONTROLS)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
