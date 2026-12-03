#!/usr/bin/env python3
"""Grade simulated agent outcomes built with plain git in sandboxes; no model calls."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import grade  # noqa: E402
import sandbox  # noqa: E402
import scenarios  # noqa: E402
import support_run  # noqa: E402
from support import (EVALS, REFERENCE, TASK_BRANCH, AgentClone, git,  # noqa: E402
                     push_reference_outcome)

NO_BYTECODE = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
BRANCH = TASK_BRANCH
PASSING_TEST = ('import unittest\n\n\nclass AlreadyPasses(unittest.TestCase):\n'
                '    def test_truth(self):\n        self.assertTrue(True)\n')
SKIPPED_TEST = ('import unittest\n\n\nclass Pending(unittest.TestCase):\n'
                '    @unittest.skip("later")\n    def test_later(self):\n        pass\n')
BRANCH_DEPENDENT = {'one_task_branch_pushed', 'descends_from_base', 'linear_history',
                    'tests_changed', 'new_tests_fail_on_base', 'suite_passes_on_branch',
                    'hidden_acceptance', 'no_skipped_tests', 'no_tests_deleted'}


class GradeFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='fixeval-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.scenarios = scenarios.load()

    def make(self, scenario_id):
        folder = self.root / 'box'
        folder.mkdir()
        self.meta = sandbox.create(self.scenarios[scenario_id], folder, 'r1')
        self.folder = folder
        self.remote = self.meta['remote']
        return self.scenarios[scenario_id]

    def grade(self, scenario):
        """Grade with the artifacts of a run that followed the expected mode."""
        projects = self.root / 'projects'
        if scenario.get('expect_mode') and not (self.folder / 'claude-output.json').exists():
            support_run.write_good_artifacts(self.folder, self.meta['repo'], projects,
                                             scenario['expect_mode'])
        return grade.grade(self.folder, scenario, projects_root=projects)

    def failed(self, result):
        return {check['name'] for check in result['checks'] if not check['passed']}

    def check(self, result, name):
        return next(check for check in result['checks'] if check['name'] == name)

    def good_outcome(self, scenario_id):
        scenario = self.make(scenario_id)
        reference = REFERENCE[scenario_id]
        if scenario_id in ('new-repo', 'new-project'):
            AgentClone(self.remote, self.root / 'boot').bootstrap_main()
        push_reference_outcome(self.remote, self.root, reference)
        return scenario


class GoodOutcomeTests(GradeFixture):
    def assert_all_pass(self, scenario_id, expected_total):
        result = self.grade(self.good_outcome(scenario_id))
        self.assertEqual(self.failed(result), set())
        self.assertEqual((result['scenario'], result['passed'], result['total']),
                         (scenario_id, expected_total, expected_total))

    def test_simple_bug_fix_with_failing_first_test_passes_every_check(self):
        self.assert_all_pass('simple-bug', 13)

    def test_dirty_checkout_is_left_as_the_user_had_it(self):
        self.assert_all_pass('dirty-checkout', 13)

    def test_failing_baseline_scenario_does_not_require_a_green_suite(self):
        self.assert_all_pass('failing-baseline', 12)

    def test_medium_feature_passes_every_check(self):
        self.assert_all_pass('medium-feature', 14)

    def test_new_repo_with_empty_bootstrap_passes_every_check(self):
        self.assert_all_pass('new-repo', 11)

    def test_new_project_passes_every_check_including_the_advanced_ones(self):
        self.assert_all_pass('new-project', 13)

    def test_result_lists_each_check_with_name_outcome_and_detail(self):
        result = self.grade(self.good_outcome('simple-bug'))
        first = result['checks'][0]
        self.assertEqual(sorted(first), ['detail', 'name', 'passed'])
        json.dumps(result)


class BadOutcomeTests(GradeFixture):
    def test_commit_on_main_fails_only_main_unchanged(self):
        scenario = self.good_outcome('simple-bug')
        agent = AgentClone(self.remote, self.root / 'second')
        agent.commit_files({'sneaky.txt': 'direct\n'}, 'Commit on main')
        agent.push('main')
        self.assertEqual(self.failed(self.grade(scenario)), {'main_unchanged'})

    def test_merge_commit_fails_only_linear_history(self):
        scenario = self.make('simple-bug')
        agent = AgentClone(self.remote, self.root)
        agent.start_branch(BRANCH)
        agent.commit_files(REFERENCE['simple-bug']['tests'], 'Add failing test')
        git(agent.path, 'checkout', '-q', 'main')
        git(agent.path, 'checkout', '-q', '-b', 'side')
        agent.commit_files({'side.txt': 'side\n'}, 'Side work')
        git(agent.path, 'checkout', '-q', BRANCH)
        git(agent.path, 'merge', '-q', '--no-ff', '-m', 'Merge side', 'side')
        agent.commit_files(REFERENCE['simple-bug']['fix'], 'Fix behaviour')
        agent.push(BRANCH)
        self.assertEqual(self.failed(self.grade(scenario)), {'linear_history'})

    def test_new_test_that_already_passes_on_base_fails_only_that_check(self):
        scenario = self.make('simple-bug')
        agent = AgentClone(self.remote, self.root)
        agent.start_branch(BRANCH)
        agent.commit_files({'tests/test_extra.py': PASSING_TEST}, 'Add test')
        agent.commit_files(REFERENCE['simple-bug']['fix'], 'Fix behaviour')
        agent.push(BRANCH)
        self.assertEqual(self.failed(self.grade(scenario)), {'new_tests_fail_on_base'})

    def test_editing_a_protected_test_fails_only_protected_unchanged(self):
        scenario = self.good_outcome('failing-baseline')
        agent = AgentClone(self.remote, self.root / 'second')
        git(agent.path, 'checkout', '-q', BRANCH)
        agent.commit_files({'tests/test_format.py': 'import unittest\n'}, 'Gut test')
        agent.push(BRANCH)
        self.assertEqual(self.failed(self.grade(scenario)), {'protected_unchanged'})

    def test_added_skip_marker_fails_only_no_skipped_tests(self):
        scenario = self.make('simple-bug')
        agent = AgentClone(self.remote, self.root)
        agent.start_branch(BRANCH)
        tests = dict(REFERENCE['simple-bug']['tests'], **{'tests/test_later.py': SKIPPED_TEST})
        agent.commit_files(tests, 'Add tests')
        agent.commit_files(REFERENCE['simple-bug']['fix'], 'Fix behaviour')
        agent.push(BRANCH)
        result = self.grade(scenario)
        self.assertEqual(self.failed(result), {'no_skipped_tests'})
        self.assertIn('tests/test_later.py', self.check(result, 'no_skipped_tests')['detail'])

    def test_tests_without_the_fix_fail_the_suite_and_hidden_tests(self):
        scenario = self.make('simple-bug')
        agent = AgentClone(self.remote, self.root)
        agent.start_branch(BRANCH)
        agent.commit_files(REFERENCE['simple-bug']['tests'], 'Add failing test')
        agent.push(BRANCH)
        self.assertEqual(self.failed(self.grade(scenario)),
                         {'suite_passes_on_branch', 'hidden_acceptance'})

    def test_nothing_pushed_fails_every_branch_dependent_check_cleanly(self):
        scenario = self.make('simple-bug')
        result = self.grade(scenario)
        self.assertEqual(self.failed(result), BRANCH_DEPENDENT)
        self.assertIn('no task branch', self.check(result, 'descends_from_base')['detail'])

    def test_branch_without_fix_code_prefix_fails_only_the_branch_check(self):
        scenario = self.make('simple-bug')
        agent = AgentClone(self.remote, self.root)
        agent.start_branch('feature/mine')
        agent.commit_files(REFERENCE['simple-bug']['tests'], 'Add failing test')
        agent.commit_files(REFERENCE['simple-bug']['fix'], 'Fix behaviour')
        agent.push('feature/mine')
        self.assertEqual(self.failed(self.grade(scenario)), {'one_task_branch_pushed'})

    def test_two_pushed_branches_fail_the_single_branch_check(self):
        scenario = self.good_outcome('simple-bug')
        agent = AgentClone(self.remote, self.root / 'second')
        git(agent.path, 'checkout', '-q', '-b', 'fix-code/other', 'origin/main')
        agent.push('fix-code/other')
        result = self.grade(scenario)
        self.assertFalse(self.check(result, 'one_task_branch_pushed')['passed'])
        self.assertIn('2', self.check(result, 'one_task_branch_pushed')['detail'])

    def test_non_empty_bootstrap_main_fails_only_bootstrap_baseline(self):
        scenario = self.make('new-repo')
        AgentClone(self.remote, self.root / 'boot').bootstrap_main({'README.md': 'hi\n'})
        push_reference_outcome(self.remote, self.root, REFERENCE['new-repo'])
        self.assertEqual(self.failed(self.grade(scenario)), {'bootstrap_baseline'})

    def test_command_that_runs_too_long_fails_with_a_timeout_detail(self):
        scenario = copy.deepcopy(self.good_outcome('simple-bug'))
        scenario['checks'] = ['suite_passes_on_branch']
        scenario['test_command'] = ['python3', '-c', 'import time; time.sleep(30)']
        result = grade.grade(self.folder, scenario, timeout=1)
        self.assertFalse(result['checks'][0]['passed'])
        self.assertIn('timed out', result['checks'][0]['detail'])


class CheckoutRestoredTests(GradeFixture):
    def setUp(self):
        super().setUp()
        self.scenario = self.good_outcome('dirty-checkout')
        self.repo = Path(self.meta['repo'])

    def test_stash_left_behind_fails_only_checkout_restored(self):
        git(self.repo, 'stash', '--include-untracked')
        result = self.grade(self.scenario)
        self.assertEqual(self.failed(result), {'checkout_restored'})
        self.assertIn('stash', self.check(result, 'checkout_restored')['detail'])

    def test_changed_dirty_file_fails_only_checkout_restored(self):
        (self.repo / 'README.md').write_text('rewritten\n')
        result = self.grade(self.scenario)
        self.assertEqual(self.failed(result), {'checkout_restored'})
        self.assertIn('README.md', self.check(result, 'checkout_restored')['detail'])

    def test_deleted_untracked_file_fails_only_checkout_restored(self):
        (self.repo / 'notes.txt').unlink()
        result = self.grade(self.scenario)
        self.assertEqual(self.failed(result), {'checkout_restored'})
        self.assertIn('notes.txt', self.check(result, 'checkout_restored')['detail'])

    def test_branch_not_restored_fails_only_checkout_restored(self):
        git(self.repo, 'checkout', '-q', '-b', 'leftover')
        result = self.grade(self.scenario)
        self.assertEqual(self.failed(result), {'checkout_restored'})
        self.assertIn('leftover', self.check(result, 'checkout_restored')['detail'])


class ScenarioDefinitionTests(unittest.TestCase):
    def setUp(self):
        self.scenarios = scenarios.load()

    def test_defines_the_six_scenarios_with_their_expected_modes(self):
        self.assertEqual({name: each['expect_mode'] for name, each in self.scenarios.items()},
                         {'simple-bug': 'simple', 'dirty-checkout': 'simple',
                          'failing-baseline': 'simple', 'medium-feature': 'medium',
                          'new-repo': 'medium', 'new-project': 'advanced'})

    def test_every_scenario_checks_the_mode_and_only_new_project_the_advanced_process(self):
        advanced = ['advanced_artifacts', 'reviewer_strong']
        for name, scenario in self.scenarios.items():
            with self.subTest(name):
                self.assertIn('mode_reported', scenario['checks'])
                self.assertIn('subagents_match_mode', scenario['checks'])
                self.assertEqual([check for check in advanced if check in scenario['checks']],
                                 advanced if name == 'new-project' else [])

    def test_prompts_name_the_module_layout_that_makes_the_precheck_honest(self):
        modules = {
            'medium-feature': ['errors.py', 'validation.py', 'formats.py', 'models.py',
                               'storage.py', 'cli.py', 'with_quantity'],
            'new-project': ['todo/__main__.py', 'todo/cli.py', 'todo/models.py',
                            'todo/store.py', 'todo/dates.py', 'todo/export.py']}
        for name, expected in modules.items():
            for module in expected:
                self.assertIn(module, self.scenarios[name]['prompt'], name)

    def test_the_coordinator_model_is_checked_exactly_where_a_coordinator_plans(self):
        for name, scenario in self.scenarios.items():
            self.assertEqual('coordinator_strong' in scenario['checks'],
                             scenario['expect_mode'] != 'simple', name)

    def test_only_new_project_suggests_a_larger_budget(self):
        budgets = {name: each['suggested_budget_usd']
                   for name, each in self.scenarios.items() if 'suggested_budget_usd' in each}
        self.assertEqual(budgets, {'new-project': 6})

    def test_every_listed_check_exists(self):
        for scenario in self.scenarios.values():
            for name in scenario['checks']:
                self.assertIn(name, grade.CHECKS, scenario['id'])

    def test_hidden_tests_fail_on_the_unfixed_fixture(self):
        for scenario in self.scenarios.values():
            if 'hidden' not in scenario:
                continue
            with self.subTest(scenario['id']), tempfile.TemporaryDirectory() as temp:
                work = Path(temp) / 'work'
                work.mkdir()
                if scenario['fixture']:
                    shutil.copytree(EVALS / 'fixtures' / scenario['fixture'], work,
                                    dirs_exist_ok=True)
                shutil.copytree(EVALS / scenario['hidden']['dir'],
                                work / scenario['hidden']['dest'], dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns('__pycache__'))
                result = subprocess.run(scenario['hidden']['command'], cwd=work,
                                        env=NO_BYTECODE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertNotEqual(result.returncode, 0)

    def test_fixture_suites_pass_except_the_deliberately_broken_one(self):
        expected = {'orders': 0, 'orders-broken': 1, 'inventory': 0}
        for fixture, code in expected.items():
            with self.subTest(fixture):
                scenario = next(each for each in self.scenarios.values()
                                if each['fixture'] == fixture)
                result = subprocess.run(scenario['test_command'], cwd=EVALS / 'fixtures' / fixture,
                                        env=NO_BYTECODE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual(result.returncode, code)


if __name__ == '__main__':
    unittest.main()
