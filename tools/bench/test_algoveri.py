# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch

if __package__:
    from . import algoveri as run, algoveri_chat
    from .algoveri_tasks import HOLE, answer, corpus, package, question
else:
    import algoveri as run
    import algoveri_chat
    from algoveri_tasks import HOLE, answer, corpus, package, question


class Tasks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crates, cls.names, _ = corpus(None)

    def test_complete_set_without_the_reference_solutions(self):
        self.assertEqual(len(self.names), 77)
        for name in self.names:
            with self.subTest(name=name):
                files = package(self.crates, name)
                text = question(files, name, '')
                self.assertEqual(text.count(HOLE), 1)
                self.assertNotIn('sort_common', text)
                self.assertNotIn('pub fn rot_left_tree', text)
                self.assertFalse(any(k.startswith(name + '/proofs/') for k in files))
                self.assertNotIn(' known = ', text)
                self.assertNotIn('fn search_at(', text)
                self.assertNotIn('while low < high', text)
                self.assertNotIn('let mut ', text)
                self.assertIn('ensures', files[f'{name}/src/lib.rt'])

    def test_only_contract_predicates_are_available_to_the_checker(self):
        for name, needed, hidden in [
                ('max_matching', ['is_max_matching', 'is_matching', 'has_edge'], ['Holds', 'Free', 'Grows', 'Closed', 'Fresh']),
                ('scc_tarjan', ['is_partition', 'path_from_to'], ['Reaches', 'Table', 'Mutual', 'Class', 'Grouped']),
                ('polymul_karatsuba', ['coeff', 'conv', 'coeffs_bounded'], ['bounded', 'shift', 'pr', 'sm']),
                ('llrbt_flipcolor', ['is_bst', 'is_node', 'black_height'], ['rot_left', 'fixup', 'toggle', 'flip'])]:
            with self.subTest(task=name):
                files = package(self.crates, name)
                self.assertFalse(any('/specs/Lemmas' in key for key in files))
                for text in ('\n'.join(files.values()), question(files, name, '')):
                    for key in needed:
                        self.assertRegex(text, rf'\b{key}\b')
                    for key in hidden:
                        self.assertNotRegex(text, rf'\b{key}\b')
                self.assertNotIn('--', question(files, name, ''))

    def test_proof_timeout_costs_a_turn_not_the_run(self):
        args = Namespace(kit=None, grind=False, rounds=2)
        reply = {'input_tokens': 12, 'output_tokens': 4, 'answer': '```body\nself.data.push(value);\n```'}
        timeout = subprocess.TimeoutExpired('prove', 300)
        with tempfile.TemporaryFile(mode='w+') as log, patch.object(run, 'completion', return_value=reply) as chat, \
                patch.object(run, 'prove', side_effect=[timeout, ([], [])]):
            self.assertEqual(run.trial(args, self.crates, 'stack_push', 'Push.', log), 'proved')
            log.seek(0)
            self.assertEqual([json.loads(row)['result'] for row in log], ['proof timeout', 'proved'])
            self.assertIn('exceeded 300 seconds', chat.call_args.args[1])
            chat.side_effect = subprocess.TimeoutExpired('model', 600)
            with self.assertRaises(subprocess.TimeoutExpired):
                run.trial(args, self.crates, 'stack_pop', 'Pop.', log)

    def test_hole_is_inside_a_total_method(self):
        files = package(self.crates, 'stack_push')
        path = 'stack_push/src/lib.rt'
        self.assertNotIn('self.data.push(', files[path])
        changed = answer(files, 'stack_push', '```body\nself.data.push(value);\n```')
        self.assertIn('self.new.data ≡ self.old.data ++ [ value ]', changed[path])
        self.assertIn('self.data.push(value);', changed[path])
        self.assertEqual(files[path].count(HOLE), 1)
        self.assertEqual(changed['Rattle.json'], files['Rattle.json'])

    def test_reject_escapes_before_prove(self):
        files = package(self.crates, 'bubble_sort')
        for body in ['}\nfn other() {', '/* } */', '#[unproved] fn bypass() {}', 'unsafe {}', 'extern fn f();',
                     '() // comment\runproved']:
            with self.subTest(body=body), self.assertRaises(ValueError):
                answer(files, 'bubble_sort', f'```body\n{body}\n```')
        for path in ('../src/lib.rt', 'proofs/../../src/lib.rt', 'specs/Lib.antt', '/proofs/Lib.antt', 'body'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                answer(files, 'bubble_sort', f'```body\n()\n```\n```{path}\n()\n```')
        for proof in ('axiom free : ⊥', 'bad = ?', 'bad = admit'):
            with self.subTest(proof=proof), self.assertRaises(ValueError):
                answer(files, 'bubble_sort', f'```body\n()\n```\n```proofs/Lib.antt\n{proof}\n```')

    def test_later_goals_visible_even_if_first_fact_fills_the_budget(self):
        first = {'crate': 'sort', 'declaration': 'sort', 'name': 'loop-i-init', 'message': 'i < n',
                 'facts': [{'name': 'long', 'text': 'x' * 14000}], 'notes': [],
                 'paste': [{'purpose': 'invariants', 'text': 'loop-i-measure'}]}
        later = dict(first, name='returns-clause-sorted')
        reason, text = run.feedback('sort', [first, later], [])
        self.assertEqual(reason, 'loop')
        self.assertIn('sort-returns-clause-sorted', text)
        self.assertEqual(text.count('loop-i-measure'), 1)
        self.assertLessEqual(len(text), 12000)

    def test_dependency_failure_cannot_cost_a_model_point(self):
        error = {'crate': 'common', 'file': 'common/src/lib.rt', 'message': 'bad dependency'}
        with self.assertRaisesRegex(ValueError, 'outside the task'):
            run.feedback('bubble_sort', [], [error])

    def test_no_sorting_dependency_in_blind_package(self):
        for name in ['k_smallest', 'quick_sort']:
            files = package(self.crates, name)
            self.assertNotIn('sort_common', json.loads(files['Rattle.json'])['crates'])
            self.assertIn('common/specs/Lib.antt', files)


class Runner(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kit = Path(tmp.name)
        (self.kit / 'VERSION').write_text('version\ncommit\n')
        self.out = self.kit / 'private'
        self.tasks = ['stack_push', 'stack_pop', 'bubble_sort']
        self.crates, _, _ = corpus(None)
        descriptions = dict.fromkeys(self.tasks, 'private description')
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch.object(run, 'corpus', return_value=(self.crates, self.tasks, descriptions)))
        patches.enter_context(patch.object(run, 'time')).monotonic.return_value = 42
        self.prove = patches.enter_context(patch.object(run, 'prove', return_value=([], [])))
        self.chat = patches.enter_context(patch.object(run, 'completion'))
        self.good = dict(input_tokens=5, output_tokens=2, answer='```body\n()\n```')
        self.bad = dict(self.good, answer='private answer\u2028continued')
        self.model = ['--transport', 'codex', '--model', 'test', '--data', '.', '--rounds', '3']
        self.meta = self.out / 'run.json'
        self.log = self.out / 'stack_pop.jsonl'
        self.summary = self.out / 'summary.json'

    def cli(self, *options, error=None, status=1):
        argv = ['algoveri.py', '--kit', str(self.kit), '--out', str(self.out), *options]
        with patch.object(sys, 'argv', argv), patch('sys.stdout', io.StringIO()), patch('sys.stderr', io.StringIO()) as err:
            if error is None:
                run.main()
            else:
                with self.assertRaises(SystemExit) as raised:
                    run.main()
                self.assertEqual(raised.exception.code, status)
                self.assertRegex(err.getvalue(), error)
                self.assertNotIn('private answer', err.getvalue())
                self.assertNotIn('private description', err.getvalue())

    def interrupt(self):
        self.chat.side_effect = [self.good, self.bad, self.bad, subprocess.TimeoutExpired('private description', 600)]
        self.cli(*self.model, error='no score: .*stack_pop round 3.*timed out')
        self.assertFalse(self.summary.exists())
        self.assertFalse((self.out / 'bubble_sort.jsonl').exists())
        self.assertEqual(len(self.log.read_bytes().splitlines()), 2)
        self.chat.reset_mock(side_effect=True)
        self.chat.return_value = self.good

    def test_resume_continues_the_exact_conversation(self):
        self.interrupt()
        self.assertEqual(json.loads(self.meta.read_text())['resumes'], 0)
        finished = self.out / 'stack_push.jsonl'
        before = finished.read_bytes()
        prefix = self.log.read_bytes().replace(b'\n', b'\r\n')
        self.log.write_bytes(prefix)
        expected = question(package(self.crates, 'stack_pop'), 'stack_pop', 'private description')
        for turn, line in enumerate(prefix.splitlines(), 1):
            row = json.loads(line)
            expected += f"\n\nAttempt {turn}:\n{row['answer']}\n\nChecker:\n{row['feedback']}\nSend a complete revision."
        self.cli(*self.model, '--resume')
        self.assertEqual([call.args[1] for call in self.chat.call_args_list],
                         [expected, question(package(self.crates, 'bubble_sort'), 'bubble_sort', 'private description')])
        self.assertEqual(finished.read_bytes(), before)
        self.assertTrue(self.log.read_bytes().startswith(prefix))
        self.assertEqual(json.loads(self.log.read_bytes()[len(prefix):])['round'], 3)
        self.assertEqual(json.loads(self.meta.read_text())['resumes'], 1)
        self.assertEqual(json.loads(self.summary.read_text()), {
            'tasks': 3, 'proved': 3, 'first_try': 2, 'attempts': 5, 'input_tokens': 25, 'output_tokens': 10,
            'task_seconds': 0, 'top_failures': [], 'resumes': 1, 'wall_seconds': 0, 'wall_seconds_scope': 'last invocation'})
        self.cli(*self.model, '--resume', error='already finished')

    def test_resume_validates_all_logs_before_work(self):
        self.interrupt()
        metadata = self.meta.read_bytes()
        lines = self.log.read_bytes().splitlines(keepends=True)
        first, last = map(json.loads, lines)
        for field, value in [('prompt_sha256', 'wrong'), ('snapshot', 'wrong'), ('task', 'stack_push'),
                             ('round', 3), ('result', 'unknown'), ('seconds', -1), ('input_tokens', True)]:
            with self.subTest(field=field):
                self.log.write_bytes(lines[0] + json.dumps({**last, field: value}).encode() + b'\n')
                self.cli(*self.model, '--resume', error=field)
        for data, error in [(lines[0] + b'{', 'incomplete'), (lines[0] + b'{\n', 'invalid JSON'),
                            (b'{"a":1,"a":1}\n', 'invalid JSON'),
                            (json.dumps(dict(first, answer='changed')).encode() + b'\n' + lines[1], 'prompt_sha256'),
                            (json.dumps(dict(first, result='proved', feedback='')).encode() + b'\n' + lines[1],
                             'after proved')]:
            with self.subTest(error=error):
                self.log.write_bytes(data)
                self.cli(*self.model, '--resume', error=error)
        self.log.write_bytes(b''.join(lines))
        (self.out / 'unexpected.jsonl').touch()
        self.cli(*self.model, '--resume', error='unexpected task log')
        self.assertEqual(self.meta.read_bytes(), metadata)
        self.chat.assert_not_called()
        self.assertFalse(self.summary.exists())

    def test_resume_requires_same_run(self):
        self.cli(*self.model, '--resume', error='existing output')
        self.interrupt()
        self.cli(*self.model, error='File exists')
        saved = json.loads(self.meta.read_text())
        self.assertEqual(saved['model_timeout'], 570)
        for key, value in [('kit', []), ('mode', 'omp'), ('tasks', self.tasks[::-1]), ('model', 'different'),
                           ('rounds', 4), ('model_timeout', 123), ('reasoning_effort', 'low'),
                           ('descriptions_sha256', 'changed')]:
            with self.subTest(key=key):
                self.meta.write_text(json.dumps({**saved, key: value}))
                self.cli(*self.model, '--resume', error=key)
        self.meta.unlink()
        self.cli(*self.model, '--resume', error='run.json')
        self.chat.assert_not_called()
        del saved['model_timeout'], saved['resumes']
        self.meta.write_text(json.dumps(saved))
        self.cli(*self.model, '--resume', '--model-timeout', '900', error='model_timeout')
        self.cli(*self.model, '--resume')
        self.assertEqual(json.loads(self.meta.read_text())['model_timeout'], 570)

    def test_timeout_and_adapter_failure_leave_the_turn_unspent(self):
        for value in ('0', '-1', '2.5'):
            self.cli(*self.model, '--model-timeout', value, error='model-timeout', status=2)
        self.cli('--grind', '--model-timeout', '570', error='control run', status=2)
        options = [*self.model, '--model-timeout', '900', 'stack_push']
        self.chat.side_effect = [subprocess.CalledProcessError(2, 'private answer'), self.good]
        self.cli(*options, error='no score: stack_push round 1')
        self.assertEqual((self.out / 'stack_push.jsonl').read_bytes(), b'')
        self.assertEqual(json.loads(self.meta.read_text())['model_timeout'], 900)
        self.assertFalse(self.summary.exists())
        self.cli('--resume', *options)
        self.assertEqual(self.chat.call_args.args[0].model_timeout, 900)
        self.assertEqual(json.loads(self.summary.read_text())['attempts'], 1)

    def test_sibling_stops_between_turns_and_resumes(self):
        options = [*self.model, '--jobs', '2', 'stack_push', 'stack_pop']
        push = question(package(self.crates, 'stack_push'), 'stack_push', 'private description')
        pop = question(package(self.crates, 'stack_pop'), 'stack_pop', 'private description')
        in_flight, stopped = Event(), Event()

        def respond(args, prompt):
            if prompt == push:
                self.assertTrue(in_flight.wait(5))
                raise subprocess.TimeoutExpired('model', 600)
            self.assertEqual(prompt, pop)
            in_flight.set()
            self.assertTrue(stopped.wait(5))
            return self.bad

        self.chat.side_effect = respond
        with patch.object(run, 'Event', return_value=stopped):
            self.cli(*options, error='stack_push round 1.*timed out')
        self.assertEqual(self.chat.call_count, 2)
        self.assertFalse(self.summary.exists())
        self.assertEqual((self.out / 'stack_push.jsonl').read_bytes(), b'')
        row = json.loads(self.log.read_bytes())
        self.assertEqual(row['round'], 1)
        self.chat.reset_mock(side_effect=True)
        self.chat.return_value = self.good
        self.cli(*options, '--resume')
        self.assertCountEqual([call.args[1] for call in self.chat.call_args_list],
                              [push, pop + run.revision(1, row['answer'], row['feedback'])])
        self.assertEqual([json.loads(line)['round'] for line in self.log.read_bytes().splitlines()], [1, 2])
        self.assertEqual(json.loads(self.summary.read_text())['attempts'], 3)

    def test_resume_requires_same_local_bundle(self):
        first, other = self.kit / 'first', self.kit / 'other'
        for bundle, weights in [(first, b'abc'), (other, b'xyz')]:
            (bundle / 'weights').mkdir(parents=True)
            (bundle / 'run').write_bytes(b'adapter')
            (bundle / 'weights/model.gguf').write_bytes(weights)
        options = ['--model', 'same', '--data', '.', 'stack_push']
        self.chat.side_effect = subprocess.TimeoutExpired('model', 600)
        self.cli('--local', str(first), *options, error='stack_push round 1')
        saved = self.meta.read_bytes()
        self.chat.reset_mock(side_effect=True)
        self.chat.return_value = self.good
        self.cli('--resume', '--local', str(other), *options, error='local_bundle_sha256')
        (first / 'run').write_bytes(b'changed')
        self.cli('--resume', '--local', str(first), *options, error='local_bundle_sha256')
        self.chat.assert_not_called()
        self.assertEqual(self.meta.read_bytes(), saved)
        (first / 'run').write_bytes(b'adapter')
        self.cli('--resume', '--local', str(first), *options)
        self.chat.assert_called_once()

    def test_grind_skips_finished_tasks(self):
        self.prove.side_effect = [([], []), subprocess.TimeoutExpired('private answer', 300), ([], [])]
        self.cli('--grind', 'stack_push', 'stack_pop', error='stack_pop round 1')
        self.cli('--resume', '--grind', 'stack_push', 'stack_pop')
        self.assertNotIn('model_timeout', json.loads(self.meta.read_text()))
        self.assertEqual(self.prove.call_count, 3)
        self.assertEqual(json.loads(self.summary.read_text())['attempts'], 2)
        self.chat.assert_not_called()

    def test_repeated_interruptions_do_not_spend_turns(self):
        self.interrupt()
        self.chat.side_effect = [subprocess.TimeoutExpired('private answer', 600), self.good, self.good]
        self.cli(*self.model, '--resume', error='stack_pop round 3')
        self.assertFalse(self.summary.exists())
        self.cli(*self.model, '--resume')
        result = json.loads(self.summary.read_text())
        self.assertEqual((result['attempts'], result['resumes']), (5, 2))

    def test_exhausted_task_is_not_retried(self):
        self.chat.side_effect = [self.bad] * 3 + [subprocess.TimeoutExpired('model', 600), self.good, self.good]
        self.cli(*self.model, error='stack_pop round 1')
        self.cli(*self.model, '--resume')
        self.assertEqual(json.loads(self.summary.read_text())['top_failures'], [['response format or edit policy', 1]])
        self.assertEqual(self.chat.call_count, 6)


class Timeout(unittest.TestCase):
    @patch.object(subprocess, 'check_output')
    def test_timeout_reaches_both_wrappers_and_the_client(self, check):
        args = Namespace(local=None, model='test', transport='codex', model_timeout=900)
        check.return_value = b'{"model":"test","answer":"text","input_tokens":1,"output_tokens":2}'
        run.completion(args, 'prompt')
        self.assertEqual(check.call_args.args[0][-3:], ['codex', 'test', '900'])
        self.assertEqual(check.call_args.kwargs['timeout'], 930)
        self.assertEqual(check.call_args.kwargs['stderr'], subprocess.DEVNULL)
        check.side_effect = subprocess.CalledProcessError(124, 'adapter')
        with self.assertRaises(subprocess.TimeoutExpired) as raised:
            run.completion(args, 'prompt')
        self.assertEqual(raised.exception.timeout, 900)
        check.side_effect = None
        args.local = Path('bundle')
        run.completion(args, 'prompt')
        self.assertEqual(check.call_args.kwargs['timeout'], 930)
        self.assertEqual(check.call_args.args[0][0], 'bwrap')
        check.side_effect = subprocess.TimeoutExpired('client', 900)
        with self.assertRaises(subprocess.TimeoutExpired):
            algoveri_chat.complete('codex', 'test', 900)
        self.assertEqual(check.call_args.kwargs['timeout'], 900)
        with self.assertRaises(subprocess.TimeoutExpired):
            algoveri_chat.complete('omp', 'test')
        self.assertEqual(check.call_args.kwargs['timeout'], 570)


@unittest.skipUnless(os.environ.get('RATTLE_PROPOSAL_KIT'), 'needs the Linux proof kit and bwrap')
class Real(unittest.TestCase):
    def test_all_projected_contracts_reach_the_checker(self):
        # One body for every return type. It must get as far as a termination goal.
        # A dangling import, for instance, must not count as the expected refusal.
        kit = Path(os.environ['RATTLE_PROPOSAL_KIT'])
        crates, names, _ = corpus(None)
        for name in names:
            with self.subTest(task=name):
                files = answer(package(crates, name), name, '```body\nloop {}\n```')
                goals, errors = run.prove(kit, files)
                self.assertIn((name, 'loop-smaller'), [(g['crate'], g['name']) for g in goals], errors)
                for error in errors:
                    # The task's hand-written size for a recursive Drop isn't part of the input.
                    self.assertEqual(error['file'], f'{name}/src/lib.rt')
                    self.assertRegex(error['message'], r'^`[\w-]+-impl-Drop-drop` is recursive and has to end, so it needs a size$')

    def test_offline_feedback_and_last_turn(self):
        # This control needs neither a model nor a connection. Reject a spec edit on each turn,
        # then submit a program on the fifteenth. The bundle must not see either host resource.
        kit = Path(os.environ['RATTLE_PROPOSAL_KIT'])
        crates, _, _ = corpus(None)
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / 'bundle'
            bundle.mkdir()
            sentinel = Path(tmp) / 'private'
            sentinel.touch()
            net = os.readlink('/proc/self/ns/net')
            adapter = bundle / 'run'
            adapter.write_text(f'''#!/usr/bin/env python3
import json, os, sys
assert not os.path.exists({str(sentinel)!r})
assert os.readlink('/proc/self/ns/net') != {net!r}
text = sys.stdin.read()
assert 'self.data.push(value);' not in text
turn = text.count('\\n\\nAttempt ') + 1
if turn > 1:
    assert 'not a proof file: specs/Lib.antt' in text
value = '```body\\n()\\n```\\n```specs/Lib.antt\\naxiom bad\\n```'
if turn == 15:
    value = '```body\\nself.data.push(value);\\n```'
print(json.dumps(dict(model='control', answer=value, input_tokens=0, output_tokens=0)))
''')
            adapter.chmod(0o700)
            args = Namespace(local=Path(os.path.relpath(bundle)), model='control', rounds=15, grind=False, kit=kit)
            with tempfile.TemporaryFile(mode='w+', encoding='utf-8') as log:
                result = run.trial(args, crates, 'stack_push', 'Push an item.', log)
                log.seek(0)
                rows = [json.loads(line) for line in log]
            self.assertEqual(result, 'proved')
            self.assertEqual(rows[-1]['round'], 15)
            self.assertEqual(rows[0]['result'], 'response format or edit policy')

    def test_grind_on_generic_method_and_refusal_in_proof_body(self):
        kit = Path(os.environ['RATTLE_PROPOSAL_KIT'])
        crates, _, _ = corpus(None)
        self.assertEqual(run.grind(kit, package(crates, 'stack_push', True), 'stack_push'), ([], []))
        _, errors = run.grind(kit, package(crates, 'stack_pop', True), 'stack_pop')
        self.assertTrue(any('grind' in error['message'] for error in errors))

    def test_wrong_result_is_not_a_proof(self):
        kit = Path(os.environ['RATTLE_PROPOSAL_KIT'])
        crates, _, _ = corpus(None)
        files = package(crates, 'stack_push')
        bad = answer(files, 'stack_push', '```body\nself.data.insert(0, value);\n```')
        goals, errors = run.prove(kit, bad)
        self.assertFalse(errors)
        self.assertIn('postcondition', run.feedback('stack_push', goals, errors))
        good = answer(files, 'stack_push', '```body\nself.data.push(value);\n```')
        self.assertEqual(run.prove(kit, good), ([], []))
