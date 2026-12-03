#!/usr/bin/env python3
"""Check local.py: dry run by default, planning, selection, the matrix, and --run."""
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import local  # noqa: E402

RUN_PY = str(Path(__file__).resolve().parent / 'run.py')
FAKE_CLAUDE = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ['FAKE_CLAUDE_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')
print(json.dumps({'total_cost_usd': 0.12, 'num_turns': 4, 'is_error': False}))
'''
ALL_IDS = ['simple-bug', 'dirty-checkout', 'failing-baseline', 'medium-feature', 'new-repo',
           'new-project']


class LocalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='fixeval-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / 'tmp').mkdir()
        (self.root / 'home').mkdir()
        self.fake = self.root / 'fake-claude'
        self.fake.write_text(FAKE_CLAUDE)
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IXUSR)
        self.log = self.root / 'fake.log'
        self.results = self.root / 'results.jsonl'
        patcher = mock.patch.dict(os.environ, {
            'FAKE_CLAUDE_LOG': str(self.log), 'TMPDIR': str(self.root / 'tmp'),
            'HOME': str(self.root / 'home')})
        patcher.start()
        self.addCleanup(patcher.stop)

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = local.main(list(args))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def guarded(self, *args):
        return self.invoke('--claude-bin', str(self.fake), '--results', str(self.results), *args)

    def test_dry_run_is_the_default_and_executes_nothing(self):
        code, out, _ = self.guarded('--scenario', 'simple-bug')
        self.assertEqual(code, 0)
        self.assertFalse(self.log.exists())
        self.assertFalse(self.results.exists())
        self.assertEqual(list((self.root / 'tmp').iterdir()), [])
        self.assertEqual(list((self.root / 'home').iterdir()), [])
        self.assertIn('simple-bug / skill / run 1', out)
        self.assertIn('Budget per run: $2.00', out)
        self.assertIn('Worst-case total spend: $2.00 (1 runs x $2.00)', out)
        self.assertIn(RUN_PY + ' --confirm-bypass --scenario simple-bug --variant skill '
                      '--runs 1 --budget-usd 2.0', out)
        self.assertEqual(out.splitlines()[-1],
                         'Nothing was executed. Add --run to execute.')

    def test_budget_default_can_be_overridden_and_scales_the_worst_case(self):
        _, out, _ = self.invoke('--scenario', 'simple-bug', '--runs', '3', '--budget-usd', '1.5')
        self.assertIn('Budget per run: $1.50', out)
        self.assertIn('Worst-case total spend: $4.50 (3 runs x $1.50)', out)
        self.assertIn('--runs 3 --budget-usd 1.5', out)
        self.assertIn('simple-bug / skill / run 3', out)

    def test_invalid_runs_and_budget_exit_2(self):
        for bad in (['--runs', '0'], ['--runs', 'x'], ['--budget-usd', '0'],
                    ['--budget-usd', '-1'], ['--budget-usd', 'abc']):
            self.assertEqual(self.invoke(*bad)[0], 2, bad)

    def test_default_selects_all_scenarios(self):
        _, out, _ = self.invoke()
        for name in ALL_IDS:
            self.assertIn(name + ' / skill / run 1', out)
        self.assertIn('(6 runs x $2.00)', out)

    def test_scenarios_select_by_repeated_flag_and_comma_list(self):
        _, out, _ = self.invoke('--scenario', 'simple-bug', '--scenarios', 'new-repo,simple-bug')
        self.assertIn('simple-bug / skill / run 1', out)
        self.assertIn('new-repo / skill / run 1', out)
        self.assertNotIn('dirty-checkout', out)
        self.assertIn('(2 runs x $2.00)', out)
        self.assertIn('--scenario simple-bug --scenario new-repo --variant', out)

    def test_unknown_scenario_exits_2_and_lists_valid_ids(self):
        code, out, err = self.invoke('--scenario', 'nope')
        self.assertEqual(code, 2)
        self.assertEqual(out, '')
        self.assertIn('Unknown scenario(s): nope', err)
        self.assertIn(', '.join(ALL_IDS), err)

    def test_list_prints_ids_with_the_prompt_s_first_sentence(self):
        code, out, _ = self.invoke('--list')
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 6)
        self.assertEqual(out.splitlines()[0], 'simple-bug  Orders of exactly 10 items should '
                         'get the 10% bulk discount, as the README and the docstring in '
                         'orders/discount.py say (10 or more), but order_total gives them no '
                         'discount.')

    def test_the_default_model_is_opus_in_the_plan_and_the_command(self):
        _, out, _ = self.invoke('--scenario', 'simple-bug')
        self.assertIn('models: model=opus, implementer_model=default', out)
        self.assertIn('--budget-usd 2.0 --model opus', out)

    def test_variant_both_plans_both_and_prints_two_commands(self):
        _, out, _ = self.invoke('--scenario', 'simple-bug', '--variant', 'both',
                                '--model', 'sonnet', '--implementer-model', 'haiku')
        self.assertIn('simple-bug / skill / run 1', out)
        self.assertIn('simple-bug / baseline / run 1', out)
        self.assertIn('(2 runs x $2.00)', out)
        self.assertIn('models: model=sonnet, implementer_model=haiku', out)
        self.assertIn('--variant skill --runs 1 --budget-usd 2.0 --model sonnet '
                      '--implementer-model haiku', out)
        self.assertIn('--variant baseline --runs 1', out)

    def test_matrix_prints_one_entry_per_scenario_variant_and_run(self):
        code, out, _ = self.invoke('--matrix', '--scenarios', 'simple-bug,new-repo',
                                   '--variant', 'both', '--runs', '2')
        self.assertEqual(code, 0)
        entries = json.loads(out)['include']
        self.assertEqual(len(entries), 8)
        self.assertEqual(entries[:3], [{'scenario': 'simple-bug', 'variant': 'skill', 'run': 1},
                                       {'scenario': 'simple-bug', 'variant': 'skill', 'run': 2},
                                       {'scenario': 'simple-bug', 'variant': 'baseline',
                                        'run': 1}])
        self.assertEqual(entries[-1], {'scenario': 'new-repo', 'variant': 'baseline', 'run': 2})
        self.assertEqual(len(out.splitlines()), 1)

    def test_matrix_all_and_validation(self):
        _, out, _ = self.invoke('--matrix', '--scenarios', 'all')
        self.assertEqual([item['scenario'] for item in json.loads(out)['include']], ALL_IDS)
        self.assertEqual(self.invoke('--matrix', '--scenarios', 'nope')[0], 2)
        self.assertEqual(self.invoke('--matrix', '--runs', 'many')[0], 2)

    def test_the_largest_allowed_matrix_stays_under_github_s_limit(self):
        _, out, _ = self.invoke('--matrix', '--variant', 'both', '--runs', '10')
        self.assertEqual(len(json.loads(out)['include']), 120)

    def test_runs_and_budget_are_capped(self):
        for bad in (['--runs', '11'], ['--budget-usd', '50.5'], ['--budget-usd', 'inf'],
                    ['--budget-usd', 'nan'], ['--budget-usd', '1e999']):
            self.assertEqual(self.invoke(*bad)[0], 2, bad)
        _, out, _ = self.invoke('--scenario', 'simple-bug', '--runs', '10', '--budget-usd', '50')
        self.assertIn('Worst-case total spend: $500.00 (10 runs x $50.00)', out)

    def test_matrix_requires_a_timeout_that_fits_the_job_limit(self):
        for bad in ('4', '51', 'x', 'inf'):
            self.assertEqual(self.invoke('--matrix', '--timeout-min', bad)[0], 2, bad)
        for good in ('5', '40', '50'):
            self.assertEqual(self.invoke('--matrix', '--timeout-min', good)[0], 0, good)

    def test_claude_code_version_must_be_latest_or_a_release(self):
        for good in ('latest', '1.2.3', '2.0.0-beta.1', '10.20.30'):
            self.assertEqual(self.invoke('--matrix', '--claude-code-version', good)[0], 0, good)
        for bad in ('1.2', '1.2.3; rm -rf /', '$(id)', 'latest ', 'v1.2.3', '', '1.2.3 --x'):
            code, _, err = self.invoke('--matrix', '--claude-code-version', bad)
            self.assertEqual(code, 2, bad)
            self.assertIn('claude_code_version', err)

    def test_matrix_writes_the_plan_summary_and_warns_on_low_budgets(self):
        summary = self.root / 'summary.md'
        summary.write_text('earlier\n')
        code, out, err = self.invoke('--matrix', '--scenarios', 'simple-bug,new-project',
                                     '--variant', 'both', '--plan-summary', str(summary))
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)['include']), 4)
        self.assertEqual(err, 'Warning: new-project suggests a budget of at least $6.00 per '
                              'run (you set $2.00)\n')
        self.assertEqual(summary.read_text(),
                         'earlier\n### fix-code evals plan\n\n'
                         '- Jobs: 4 (scenario x variant x run)\n'
                         '- Budget per run: $2.00\n'
                         '- Worst-case total spend: $8.00\n'
                         '- Warning: new-project suggests a budget of at least $6.00 per '
                         'run (you set $2.00)\n')

    def test_run_executes_run_main_with_confirm_bypass_once_per_variant(self):
        code, out, _ = self.guarded('--run', '--scenario', 'simple-bug', '--variant', 'both')
        self.assertEqual(code, 0)
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0][1].startswith('/fixeval:fix-code '))
        self.assertIn('--disable-slash-commands', calls[1])
        self.assertIn('bypassed permissions', out)
        self.assertIn('~/workspace/worktrees/fixeval-*', out)
        lines = [json.loads(line) for line in self.results.read_text().splitlines()]
        self.assertEqual([(item['variant'], item['cost_usd']) for item in lines],
                         [('skill', 0.12), ('baseline', 0.12)])
        self.assertEqual(calls[0][calls[0].index('--max-budget-usd') + 1], '2.0')

    def test_budget_below_a_scenario_s_suggestion_warns_in_the_plan(self):
        _, out, _ = self.invoke('--scenario', 'new-project')
        self.assertIn('Warning: new-project suggests a budget of at least $6.00 per run '
                      '(you set $2.00)', out)
        self.assertEqual(out.splitlines()[-1], 'Nothing was executed. Add --run to execute.')

    def test_no_warning_when_the_budget_meets_the_suggestion_or_none_is_made(self):
        self.assertNotIn('Warning', self.invoke('--scenario', 'new-project',
                                                '--budget-usd', '6')[1])
        self.assertNotIn('Warning', self.invoke('--scenario', 'simple-bug')[1])

    def test_run_prints_the_budget_warning_before_executing(self):
        _, out, _ = self.guarded('--run', '--scenario', 'new-project')
        self.assertIn('Warning: new-project suggests a budget of at least $6.00', out)
        self.assertLess(out.index('Warning: new-project'), out.index('WARNING: the agent runs'))

    def test_run_returns_non_zero_when_an_invocation_errors(self):
        code, _, _ = self.invoke('--run', '--scenario', 'simple-bug', '--results',
                                 str(self.results), '--claude-bin', str(self.root / 'missing'))
        self.assertEqual(code, 1)


if __name__ == '__main__':
    unittest.main()
