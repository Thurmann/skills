#!/usr/bin/env python3
"""Check the mode and process checks against synthetic transcripts and run artifacts."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import grade  # noqa: E402
import sandbox  # noqa: E402
import scenarios  # noqa: E402
import support_run as run_files  # noqa: E402
from support import git  # noqa: E402

ADVANCED = run_files.GOOD_SPAWNS['advanced']


class ProcessFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='fixeval-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.folder = self.root / 'box'
        self.folder.mkdir()
        self.projects = self.root / 'projects'
        self.base = scenarios.load()['simple-bug']
        self.meta = None

    def grade(self, check, expect_mode):
        scenario = dict(copy.deepcopy(self.base), checks=[check], expect_mode=expect_mode)
        if self.meta is None:
            self.meta = sandbox.create(scenario, self.folder, 'r1')
        result = grade.grade(self.folder, scenario, projects_root=self.projects)
        return result['checks'][0]['passed'], result['checks'][0]['detail']

    def output(self, text):
        run_files.write_claude_output(self.folder, text)

    def agents(self, spawns, **kwargs):
        run_files.write_transcript(self.projects, spawns, **kwargs)

    def guard(self, **kwargs):
        self.grade('mode_reported', 'simple')  # Creates the sandbox and its repository.
        return run_files.write_guard_state(self.meta['repo'], self.root / 'area', **kwargs)


class ModeReportedTests(ProcessFixture):
    def test_accepts_the_common_ways_of_stating_the_mode(self):
        for text in ('Mode: Medium', '**Medium** mode', 'Precheck: Medium - five files',
                     'precheck result: MEDIUM', 'mode=medium', 'Mode: **Medium**'):
            with self.subTest(text):
                self.output('Done.\n' + text + '\nPR blocked.')
                self.assertEqual(self.grade('mode_reported', 'medium'),
                                 (True, 'reported mode: medium'))

    def test_a_different_mode_fails_with_both_named(self):
        self.output('Mode: Simple (one file)')
        self.assertEqual(self.grade('mode_reported', 'medium'),
                         (False, 'reported mode simple, expected medium'))

    def test_the_last_statement_wins_so_escalations_count(self):
        self.output('Mode: Simple. Later: escalated to Advanced mode after the review.')
        self.assertEqual(self.grade('mode_reported', 'advanced'),
                         (True, 'reported mode: advanced'))
        self.assertFalse(self.grade('mode_reported', 'simple')[0])

    def test_a_report_without_any_mode_fails(self):
        self.output('All done, branch pushed.')
        self.assertEqual(self.grade('mode_reported', 'simple'),
                         (False, 'the final report states no mode'))

    def test_missing_claude_output_fails_clearly(self):
        passed, detail = self.grade('mode_reported', 'simple')
        self.assertFalse(passed)
        self.assertIn('claude-output.json', detail)


class SubagentsMatchModeTests(ProcessFixture):
    def check(self, mode, spawns):
        run_files.write_claude_output(self.folder, 'Mode: ' + mode)
        self.agents(spawns)
        return self.grade('subagents_match_mode', mode)

    def test_simple_allows_none_or_one_helper(self):
        self.assertTrue(self.check('simple', [])[0])
        self.assertTrue(self.check('simple', [('Implement the fix', 'haiku')])[0])

    def test_a_spawn_repeated_in_the_transcript_counts_once(self):
        # Real transcripts can log the same tool call in more than one entry.
        repeated = dict(description='Implement the fix', tool_id='toolu_1')
        self.assertTrue(self.check('simple', [repeated, repeated])[0])

    def test_a_precheck_subagent_does_not_count(self):
        spawns = [('Precheck: classify the request', 'haiku'), ('Implement the fix', 'haiku')]
        self.assertTrue(self.check('simple', spawns)[0])

    def test_simple_rejects_two_subagents_a_tester_or_a_reviewer(self):
        two = [('Implement the fix', None), ('Implement more', None)]
        self.assertFalse(self.check('simple', two)[0])
        self.assertFalse(self.check('simple', [('Tester writes tests', None)])[0])
        self.assertFalse(self.check('simple', [('Review the diff', None)])[0])

    def test_medium_needs_an_implementer_and_no_tester(self):
        self.assertEqual(self.check('medium', [('Implement storage unit', 'sonnet')]),
                         (True, 'found: implementer (Implement storage unit)'))
        passed, detail = self.check('medium', [])
        self.assertEqual((passed, detail), (False, 'medium needs an implementer subagent; '
                                                  'found: no subagents'))
        passed, detail = self.check('medium', [('Implement x', None), ('Tester: tests', None)])
        self.assertFalse(passed)
        self.assertIn('no tester', detail)

    def test_advanced_with_all_four_roles_passes(self):
        passed, detail = self.check('advanced', ADVANCED)
        self.assertTrue(passed)
        self.assertEqual(detail, 'found: architect (Architect plans the todo CLI); tester '
                                 '(Tester writes failing tests); implementer (Implementer '
                                 'builds the store); reviewer (Reviewer inspects the diff)')

    def test_advanced_without_an_architect_fails_naming_the_gap(self):
        passed, detail = self.check('advanced', ADVANCED[1:])
        self.assertFalse(passed)
        self.assertIn('missing architect', detail)

    def test_advanced_with_one_agent_as_tester_and_implementer_fails(self):
        spawns = [ADVANCED[0], ('Implementer writes the tests and the code', 'sonnet'),
                  ADVANCED[3]]
        passed, detail = self.check('advanced', spawns)
        self.assertFalse(passed)
        self.assertIn('missing tester', detail)

    def test_roles_come_from_the_prompt_when_the_description_has_no_keyword(self):
        spawns = [dict(description='Task 3', prompt='You are the reviewer of this change.')]
        passed, detail = self.check('advanced', spawns)
        self.assertIn('reviewer (Task 3)', detail)

    def test_the_task_tool_name_counts_as_a_spawn(self):
        spawns = [dict(description='Implement storage', tool='Task')]
        self.assertTrue(self.check('medium', spawns)[0])

    def test_metadata_files_add_agents_the_transcript_did_not_show(self):
        run_files.write_claude_output(self.folder, 'Mode: medium')
        self.agents([])
        run_files.write_meta(self.projects, [{'agentType': 'general-purpose',
                                              'description': 'Implement storage',
                                              'model': 'sonnet'}])
        self.assertTrue(self.grade('subagents_match_mode', 'medium')[0])

    def test_missing_transcript_fails_clearly(self):
        run_files.write_claude_output(self.folder, 'Mode: simple')
        passed, detail = self.grade('subagents_match_mode', 'simple')
        self.assertFalse(passed)
        self.assertIn('no transcript for session sess-1', detail)

    def test_missing_session_id_fails_clearly(self):
        run_files.write_claude_output(self.folder, 'Mode: simple', session_id=None)
        self.assertIn('no session_id', self.grade('subagents_match_mode', 'simple')[1])


class AdvancedArtifactsTests(ProcessFixture):
    def test_plan_and_two_units_pass(self):
        self.guard(units=2)
        self.assertEqual(self.grade('advanced_artifacts', 'advanced'),
                         (True, 'plan.md present; 2 units in the guard state'))

    def test_missing_plan_fails(self):
        self.guard(plan=False)
        passed, detail = self.grade('advanced_artifacts', 'advanced')
        self.assertFalse(passed)
        self.assertIn('no .fix-code-progress/plan.md', detail)

    def test_fewer_than_two_units_fail(self):
        self.guard(units=1)
        self.assertEqual(self.grade('advanced_artifacts', 'advanced'),
                         (False, 'the guard state lists 1 unit(s), expected at least 2'))

    def test_no_guard_state_fails_clearly(self):
        passed, detail = self.grade('advanced_artifacts', 'advanced')
        self.assertFalse(passed)
        self.assertIn('no guard state', detail)

    def test_plan_is_found_through_git_worktree_list_when_the_state_worktree_has_none(self):
        stale = self.guard(units=2, plan=False)
        git(self.meta['repo'], 'worktree', 'add', '-q', '-b', 'fix-code/x', str(self.root / 'wt'))
        (self.root / 'wt' / '.fix-code-progress').mkdir()
        (self.root / 'wt' / '.fix-code-progress' / 'plan.md').write_text('plan')
        self.assertTrue(stale.is_dir())
        self.assertEqual(self.grade('advanced_artifacts', 'advanced'),
                         (True, 'plan.md present; 2 units in the guard state'))


class ReviewerStrongTests(ProcessFixture):
    def check(self, spawns, main_model=run_files.MAIN_MODEL):
        run_files.write_claude_output(self.folder, 'Mode: advanced')
        self.agents(spawns, main_model=main_model)
        return self.grade('reviewer_strong', 'advanced')

    def test_an_opus_reviewer_passes(self):
        self.assertEqual(self.check(ADVANCED),
                         (True, 'reviewer model: opus'))

    def test_sonnet_and_haiku_reviewers_fail(self):
        for model in ('sonnet', 'claude-haiku-4-5'):
            weak = ADVANCED[:3] + [('Reviewer inspects the diff', model)]
            self.assertEqual(self.check(weak),
                             (False, 'reviewer model ' + model + ' is not a strong model'))

    def test_inherited_model_is_the_main_model(self):
        inherited = ADVANCED[:3] + [('Reviewer inspects the diff', None)]
        self.assertEqual(self.check(inherited),
                         (True, 'reviewer model: inherited claude-opus-4-5'))
        passed, detail = self.check(inherited, main_model='claude-sonnet-4-5')
        self.assertEqual((passed, detail), (False, 'reviewer model inherited '
                                                   'claude-sonnet-4-5 is not a strong model'))

    def test_metadata_supplies_the_model_the_spawn_did_not_name(self):
        inherited = ADVANCED[:3] + [('Reviewer inspects the diff', None)]
        run_files.write_meta(self.projects, [{'description': 'Reviewer inspects the diff',
                                              'model': 'haiku'}])
        self.assertEqual(self.check(inherited)[0], False)

    def test_no_reviewer_fails(self):
        self.assertEqual(self.check(ADVANCED[:3]), (False, 'no reviewer subagent found'))

    def test_missing_transcript_fails_clearly(self):
        run_files.write_claude_output(self.folder, 'Mode: advanced')
        self.assertIn('no transcript', self.grade('reviewer_strong', 'advanced')[1])


if __name__ == '__main__':
    unittest.main()
