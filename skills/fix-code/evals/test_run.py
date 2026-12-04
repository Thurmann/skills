#!/usr/bin/env python3
"""Check prompt and command construction, and drive run.py with a fake claude binary."""
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prompts  # noqa: E402
import run  # noqa: E402
import scenarios  # noqa: E402
import support_run  # noqa: E402

REMOTE = '/tmp/box/remote.git'
NOTE = ('Sandbox note: origin is the local bare repository at /tmp/box/remote.git; there is no '
        'forge, so a pull request cannot be created: push the task branch and report the PR '
        'as blocked.')
FAKE_CLAUDE = '''#!/usr/bin/env python3
import json, os, sys
plugin = sys.argv[sys.argv.index('--plugin-dir') + 1] if '--plugin-dir' in sys.argv else None
log = {'argv': sys.argv[1:], 'cwd': os.getcwd()}
if plugin:
    log['plugin_json'] = json.load(open(plugin + '/.claude-plugin/plugin.json'))
    log['skill_md'] = open(plugin + '/skills/fix-code/SKILL.md').read()
    log['skill_is_link'] = os.path.islink(plugin + '/skills/fix-code')
    log['has_skill_md'] = os.path.isfile(plugin + '/skills/fix-code/SKILL.md')
json.dump(log, open(os.environ['FAKE_CLAUDE_LOG'], 'w'))
print(json.dumps({'total_cost_usd': 0.12, 'duration_ms': 3000, 'num_turns': 4,
                  'is_error': False, 'subtype': 'success', 'result': 'done',
                  'session_id': 'sess-123'}))
'''

USAGE_LIMIT_CLAUDE = '''#!/usr/bin/env python3
import json, sys
print(json.dumps({'subtype': 'success', 'is_error': True, 'total_cost_usd': 0.03,
                  'result': "You've hit your 5-hour limit \\u00b7 resets 10:10pm (Europe/Oslo)"}))
sys.exit(1)
'''
NOT_JSON_CLAUDE = '''#!/usr/bin/env python3
print('Segmentation fault, core dumped')
'''
BUDGET_STOP_CLAUDE = '''#!/usr/bin/env python3
import json, sys
print(json.dumps({'subtype': 'error_max_budget_usd', 'is_error': True, 'total_cost_usd': 2.01}))
sys.exit(1)
'''
EXIT_ONE_CLAUDE = '''#!/usr/bin/env python3
import json, sys
print(json.dumps({'subtype': 'success', 'is_error': False, 'result': 'done'}))
sys.exit(1)
'''

HANGING_CLAUDE = '''#!/usr/bin/env python3
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
open(os.environ['FAKE_CLAUDE_LOG'], 'w').write(str(child.pid))
time.sleep(60)
'''
BACKGROUND_CLAUDE = '''#!/usr/bin/env python3
import os, subprocess, sys
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
open(os.environ['FAKE_CLAUDE_LOG'], 'w').write(str(child.pid))
print('{}')
'''
NO_SESSION_CLAUDE = '''#!/usr/bin/env python3
import json, os, sys
json.dump({'argv': sys.argv[1:]}, open(os.environ['FAKE_CLAUDE_LOG'], 'w'))
print('{}')
'''
SILENT_HANGING_CLAUDE = '''#!/usr/bin/env python3
import json, os, sys, time
json.dump({'argv': sys.argv[1:]}, open(os.environ['FAKE_CLAUDE_LOG'], 'w'))
time.sleep(60)
'''
SABOTAGING_CLAUDE = '''#!/usr/bin/env python3
import os
os.remove(os.path.join(os.path.dirname(os.getcwd()), 'meta.json'))
print('{}')
'''


class PromptTests(unittest.TestCase):
    scenario = {'id': 'x', 'prompt': 'Fix the thing.'}

    def test_skill_variant_invokes_the_plugin_skill_and_adds_the_sandbox_note(self):
        prompt = prompts.build_prompt(self.scenario, 'skill', REMOTE)
        self.assertEqual(prompt, '/fixeval:fix-code Fix the thing.\n\n' + NOTE)

    def test_baseline_variant_sends_the_plain_task(self):
        prompt = prompts.build_prompt(self.scenario, 'baseline', REMOTE)
        self.assertEqual(prompt, 'Fix the thing.\n\n' + NOTE)

    def test_forced_mode_is_appended(self):
        scenario = dict(self.scenario, mode='simple')
        prompt = prompts.build_prompt(scenario, 'skill', REMOTE)
        self.assertEqual(prompt, '/fixeval:fix-code Fix the thing.\n\nmode=simple\n\n' + NOTE)

    def test_implementer_model_sets_implementer_and_tester(self):
        prompt = prompts.build_prompt(self.scenario, 'skill', REMOTE, implementer_model='haiku')
        self.assertIn('\n\nimplementer_model=haiku tester_model=haiku\n\n', prompt)


class CommandTests(unittest.TestCase):
    def test_skill_variant_loads_the_plugin_dir(self):
        command = prompts.build_command('P', 'skill', 2.5, model='opus', plugin_dir='/p')
        self.assertEqual(command, [
            'claude', '-p', 'P', '--output-format', 'json', '--permission-mode',
            'bypassPermissions', '--max-budget-usd', '2.5', '--model', 'opus',
            '--plugin-dir', '/p'])

    def test_baseline_variant_disables_slash_commands(self):
        command = prompts.build_command('P', 'baseline', 1, claude_bin='/bin/fake')
        self.assertEqual(command, [
            '/bin/fake', '-p', 'P', '--output-format', 'json', '--permission-mode',
            'bypassPermissions', '--max-budget-usd', '1', '--disable-slash-commands'])


class RunTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='fixeval-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.fake = self.root / 'fake-claude'
        self.fake.write_text(FAKE_CLAUDE)
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IXUSR)
        self.log = self.root / 'fake.log'
        self.results = self.root / 'results.jsonl'
        (self.root / 'work').mkdir()
        patcher = mock.patch.dict(os.environ, {'FAKE_CLAUDE_LOG': str(self.log)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def install(self, script):
        self.fake.write_text(script)

    def results_lines(self):
        return [json.loads(line) for line in self.results.read_text().splitlines()]

    def invoke(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        args = ['--scenario', 'simple-bug', '--claude-bin', str(self.fake), '--results',
                str(self.results), '--worktrees-root', str(self.root / 'worktrees'),
                '--projects-root', str(self.root / 'projects'),
                '--work-dir', str(self.root / 'work'), *extra]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_refuses_to_run_without_confirm_bypass(self):
        code, _, err = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn('bypass', err)
        self.assertFalse(self.log.exists())

    def test_rejects_an_unknown_scenario(self):
        code, _, err = self.invoke('--confirm-bypass', '--scenario', 'nope')
        self.assertEqual(code, 2)
        self.assertIn('nope', err)

    def test_skill_run_uses_a_temporary_plugin_and_records_the_result(self):
        code, out, _ = self.invoke('--confirm-bypass', '--model', 'haiku', '--budget-usd', '3')
        self.assertEqual(code, 0)
        log = json.loads(self.log.read_text())
        self.assertEqual(log['plugin_json'], {'name': 'fixeval', 'version': '0.0.0',
                                              'description': 'fix-code under evaluation'})
        skill_md = Path(run.__file__).resolve().parents[1] / 'SKILL.md'
        self.assertEqual(log['skill_md'], skill_md.read_text())
        self.assertTrue(log['argv'][1].startswith('/fixeval:fix-code '))
        self.assertTrue(Path(log['cwd']).name.startswith('fixeval-simple-bug-'))
        line = json.loads(self.results.read_text())
        self.assertEqual((line['scenario'], line['variant'], line['model']),
                         ('simple-bug', 'skill', 'haiku'))
        self.assertEqual((line['cost_usd'], line['num_turns'], line['total']), (0.12, 4, 13))
        self.assertEqual(line['passed'], 2)
        self.assertIn('simple-bug', out)
        self.assertFalse(Path(log['cwd']).exists())

    def test_record_holds_claude_s_session_id(self):
        self.invoke('--confirm-bypass')
        self.assertEqual(self.results_lines()[0]['session_id'], 'sess-123')

    def passed_session_id(self):
        argv = json.loads(self.log.read_text())['argv']
        return argv[argv.index('--session-id') + 1]

    def test_passes_claude_a_fresh_session_id(self):
        self.invoke('--confirm-bypass')
        self.assertEqual(uuid.UUID(self.passed_session_id()).version, 4)

    def test_session_id_is_the_one_passed_when_claude_reports_none(self):
        self.install(NO_SESSION_CLAUDE)
        self.invoke('--confirm-bypass')
        self.assertEqual(self.results_lines()[0]['session_id'], self.passed_session_id())

    def test_a_timed_out_run_still_looks_up_its_transcript(self):
        self.install(SILENT_HANGING_CLAUDE)
        self.invoke('--confirm-bypass', '--timeout-min', '0.03')
        session = self.passed_session_id()
        line = self.results_lines()[0]
        self.assertEqual((line['timed_out'], line['session_id']), (True, session))
        details = {check['name']: check['detail'] for check in line['checks']}
        self.assertIn('no transcript for session ' + session, details['subagents_match_mode'])

    def test_default_budget_is_two_dollars(self):
        self.invoke('--confirm-bypass')
        argv = json.loads(self.log.read_text())['argv']
        self.assertEqual(argv[argv.index('--max-budget-usd') + 1], '2.0')

    def test_record_holds_the_result_subtype_and_a_budget_stop(self):
        self.invoke('--confirm-bypass')
        self.assertEqual(self.results_lines()[0]['subtype'], 'success')
        self.install(FAKE_CLAUDE.replace("'subtype': 'success'",
                                         "'subtype': 'error_max_budget_usd'"
                                         ).replace("'is_error': False", "'is_error': True"))
        self.invoke('--confirm-bypass')
        stopped = self.results_lines()[1]
        self.assertEqual((stopped['subtype'], stopped['is_error']), ('error_max_budget_usd', True))

    def test_runs_and_budget_are_capped_and_must_be_finite(self):
        for bad in (['--runs', '11'], ['--runs', '0'], ['--budget-usd', '50.5'],
                    ['--budget-usd', '0'], ['--budget-usd', 'inf'], ['--budget-usd', 'nan']):
            with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
                run.parse_args(['--confirm-bypass', *bad])
            self.assertEqual(caught.exception.code, 2, bad)

    def test_a_usage_limit_error_is_an_errored_run_whose_checks_are_kept(self):
        self.install(USAGE_LIMIT_CLAUDE)
        code, out, _ = self.invoke('--confirm-bypass')
        line = self.results_lines()[0]
        self.assertEqual(code, 1)
        self.assertEqual(line['error'], "claude error: You've hit your 5-hour limit \u00b7 "
                                        "resets 10:10pm (Europe/Oslo)")
        self.assertEqual((line['is_error'], line['exit_code'], line['cost_usd']),
                         (True, 1, 0.03))
        self.assertEqual(len(line['checks']), 13)
        self.assertIn('error', out.splitlines()[1])
        self.assertIn("claude error: You've hit your 5-hour limit", out)

    def test_a_long_error_result_is_cut_short(self):
        self.install(USAGE_LIMIT_CLAUDE.replace("You've hit", 'x' * 200 + " hit"))
        self.invoke('--confirm-bypass')
        error = self.results_lines()[0]['error']
        self.assertTrue(error.startswith('claude error: xxx'))
        self.assertTrue(error.endswith('\u2026'))
        self.assertLess(len(error), 100)

    def test_output_that_is_not_json_is_an_errored_run(self):
        self.install(NOT_JSON_CLAUDE)
        self.invoke('--confirm-bypass')
        self.assertEqual(self.results_lines()[0]['error'], 'claude produced no JSON output')

    def test_a_non_zero_exit_with_valid_non_error_json_is_scored(self):
        self.install(EXIT_ONE_CLAUDE)
        code, _, _ = self.invoke('--confirm-bypass')
        line = self.results_lines()[0]
        self.assertNotIn('error', line)
        self.assertEqual((code, line['exit_code'], len(line['checks'])), (0, 1, 13))

    def test_a_budget_stop_is_scored_not_an_error(self):
        self.install(BUDGET_STOP_CLAUDE)
        code, _, _ = self.invoke('--confirm-bypass')
        line = self.results_lines()[0]
        self.assertNotIn('error', line)
        self.assertEqual((code, line['subtype'], line['cost_usd']),
                         (0, 'error_max_budget_usd', 2.01))

    def test_a_timeout_is_a_scored_failed_run_not_an_error(self):
        self.install(HANGING_CLAUDE)
        code, _, _ = self.invoke('--confirm-bypass', '--timeout-min', '0.03')
        self.addCleanup(self.kill_quietly, int(self.log.read_text()))
        line = self.results_lines()[0]
        self.assertNotIn('error', line)
        self.assertEqual((code, line['timed_out'], len(line['checks'])), (0, True, 13))

    def test_the_default_model_is_opus_and_an_explicit_model_wins(self):
        self.invoke('--confirm-bypass')
        argv = json.loads(self.log.read_text())['argv']
        self.assertEqual(argv[argv.index('--model') + 1], 'opus')
        self.assertEqual(self.results_lines()[0]['model'], 'opus')
        self.invoke('--confirm-bypass', '--model', 'sonnet')
        argv = json.loads(self.log.read_text())['argv']
        self.assertEqual(argv[argv.index('--model') + 1], 'sonnet')

    def test_claude_output_is_saved_in_the_sandbox_for_grading(self):
        self.invoke('--confirm-bypass', '--keep')
        sandbox_dir = Path(json.loads(self.log.read_text())['cwd']).parent
        saved = json.loads((sandbox_dir / 'claude-output.json').read_text())
        self.assertEqual((saved['result'], saved['session_id']), ('done', 'sess-123'))

    def test_process_checks_read_the_transcript_found_under_projects_root(self):
        self.install(FAKE_CLAUDE.replace("'result': 'done'", "'result': 'Mode: Simple'"))
        support_run.write_transcript(self.root / 'projects', [], session_id='sess-123')
        self.invoke('--confirm-bypass')
        line = self.results_lines()[0]
        found = {check['name']: check['passed'] for check in line['checks']}
        self.assertEqual((found['mode_reported'], found['subagents_match_mode']), (True, True))
        self.assertEqual(line['passed'], 4)

    def test_baseline_run_passes_no_plugin_and_keep_leaves_the_sandbox(self):
        code, _, _ = self.invoke('--confirm-bypass', '--variant', 'baseline', '--keep')
        self.assertEqual(code, 0)
        log = json.loads(self.log.read_text())
        self.assertIn('--disable-slash-commands', log['argv'])
        self.assertNotIn('--plugin-dir', log['argv'])
        self.assertTrue(Path(log['cwd']).exists())

    def test_runs_option_repeats_the_scenario(self):
        self.invoke('--confirm-bypass', '--runs', '2')
        self.assertEqual(len(self.results.read_text().splitlines()), 2)

    def test_copies_the_skill_into_the_plugin_instead_of_linking(self):
        # Claude Code does not load a plugin skill whose directory is a symlink.
        self.invoke('--confirm-bypass')
        log = json.loads(self.log.read_text())
        self.assertFalse(log['skill_is_link'])
        self.assertTrue(log['has_skill_md'])

    def test_missing_claude_binary_is_recorded_and_the_batch_continues(self):
        code, out, _ = self.invoke('--confirm-bypass', '--runs', '2', '--claude-bin',
                                   str(self.root / 'no-such-claude'))
        self.assertEqual(code, 1)
        lines = self.results_lines()
        self.assertEqual(len(lines), 2)
        self.assertIn('no-such-claude', lines[0]['error'])
        self.assertEqual((lines[0]['passed'], lines[0]['total']), (0, 13))
        self.assertIn('scenario', out)
        self.assertEqual(list((self.root / 'work').iterdir()), [])

    def test_cleanup_failure_keeps_the_original_error_and_still_removes_the_work_dir(self):
        self.install(SABOTAGING_CLAUDE)
        code, _, _ = self.invoke('--confirm-bypass')
        self.assertEqual(code, 1)
        line = self.results_lines()[0]
        self.assertIn('meta.json', line['error'])
        self.assertIn('not a sandbox', line['cleanup_error'])
        self.assertEqual(list((self.root / 'work').iterdir()), [])

    def test_timeout_kills_the_whole_process_group(self):
        self.install(HANGING_CLAUDE)
        self.invoke('--confirm-bypass', '--timeout-min', '0.03')
        self.assertTrue(self.results_lines()[0]['timed_out'])
        pid = int(self.log.read_text())
        self.addCleanup(self.kill_quietly, pid)
        for _ in range(40):
            if not self.alive(pid):
                break
            time.sleep(0.05)
        self.assertFalse(self.alive(pid))

    def assert_dies(self, pid):
        self.addCleanup(self.kill_quietly, pid)
        for _ in range(40):
            if not self.alive(pid):
                return
            time.sleep(0.05)
        self.fail('process ' + str(pid) + ' is still running')

    def wait_for_pid_log(self):
        for _ in range(100):
            if self.log.exists() and self.log.read_text():
                return int(self.log.read_text())
            time.sleep(0.05)
        self.fail('fake claude did not start')

    def test_background_children_do_not_outlive_a_finished_run(self):
        self.install(BACKGROUND_CLAUDE)
        self.invoke('--confirm-bypass')
        self.assert_dies(int(self.log.read_text()))

    def test_interrupt_kills_claude_and_its_children_and_cleans_up(self):
        self.install(HANGING_CLAUDE)
        test, original = self, subprocess.Popen.communicate

        def interrupt(process, *args, **kwargs):
            if process.args[0] != str(test.fake):  # Only claude is interrupted, not git.
                return original(process, *args, **kwargs)
            test.wait_for_pid_log()
            raise KeyboardInterrupt

        with mock.patch.object(subprocess.Popen, 'communicate', interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.invoke('--confirm-bypass')
        self.assert_dies(int(self.log.read_text()))
        self.assertEqual(list((self.root / 'work').iterdir()), [])

    def test_unexpected_exception_propagates_after_cleanup(self):
        original = subprocess.Popen.communicate

        def fail(process, *args, **kwargs):
            if process.args[0] != str(self.fake):
                return original(process, *args, **kwargs)
            raise KeyError('boom')

        with mock.patch.object(subprocess.Popen, 'communicate', fail):
            with self.assertRaises(KeyError):
                self.invoke('--confirm-bypass')
        self.assertEqual(list((self.root / 'work').iterdir()), [])

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    @staticmethod
    def kill_quietly(pid):
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass


if __name__ == '__main__':
    unittest.main()
