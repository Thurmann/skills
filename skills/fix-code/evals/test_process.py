#!/usr/bin/env python3
"""Check the mode and process checks against synthetic transcripts and run artifacts."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks_process  # noqa: E402
import grade  # noqa: E402
import sandbox  # noqa: E402
import scenarios  # noqa: E402
import support_run as run_files  # noqa: E402
import transcripts  # noqa: E402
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
    def mode(self, text, expected):
        self.output(text)
        return self.grade('mode_reported', expected)

    def test_accepts_the_common_ways_of_stating_the_mode(self):
        for text in ('Mode: Medium', '**Medium** mode', 'Precheck: Medium - five files',
                     'precheck result: MEDIUM', 'mode=medium', 'Mode: **Medium**',
                     '**Mode:** **Medium**', '- **Mode**: `medium`'):
            with self.subTest(text):
                self.assertEqual(self.mode('Done.\n' + text + '\nPR blocked.', 'medium'),
                                 (True, 'reported mode: medium'))

    def test_a_different_mode_fails_with_both_named(self):
        self.assertEqual(self.mode('Mode: Simple (one file)', 'medium'),
                         (False, 'reported mode simple, expected medium'))

    def test_the_first_statement_wins_over_later_mentions(self):
        self.assertTrue(self.mode('Mode: Medium (Simple mode was ruled out)', 'medium')[0])
        self.assertTrue(self.mode('Precheck (confidence medium): Advanced', 'advanced')[0])
        self.assertTrue(self.mode('Mode: Simple. A Medium mode task would differ.',
                                  'simple')[0])

    def test_only_an_explicit_escalation_overrides_the_first_statement(self):
        self.assertTrue(self.mode('Mode: Simple ... later escalated to Medium', 'medium')[0])
        self.assertTrue(self.mode('Mode: Simple. Escalated from Simple to Advanced mode.',
                                  'advanced')[0])
        self.assertTrue(self.mode('Mode: Simple -> Medium after the diff grew', 'medium')[0])
        self.assertFalse(self.mode('Mode: Simple ... later escalated to Medium', 'simple')[0])

    def test_a_negated_escalation_does_not_override(self):
        self.assertTrue(self.mode('Mode: Simple. No escalation to Advanced was needed.',
                                  'simple')[0])
        self.assertTrue(self.mode('Mode: Medium; did not escalate to Advanced.', 'medium')[0])

    def test_a_report_without_any_mode_fails(self):
        self.assertEqual(self.mode('All done, branch pushed.', 'simple'),
                         (False, 'the final report states no mode'))

    def test_missing_claude_output_fails_clearly(self):
        passed, detail = self.grade('mode_reported', 'simple')
        self.assertFalse(passed)
        self.assertIn('claude-output.json', detail)


class SkillReportLineTests(unittest.TestCase):
    """The report line SKILL.md prescribes must be one that mode_reported can read."""

    def test_skill_prescribes_mode_lines_that_the_grader_reads(self):
        skill = (Path(__file__).resolve().parents[1] / 'SKILL.md').read_text()
        for line, mode in (('Mode: Simple', 'simple'), ('Mode: Medium', 'medium'),
                           ('Mode: Advanced', 'advanced'),
                           ('Mode: Medium (escalated from Simple)', 'medium')):
            with self.subTest(line):
                self.assertTrue('`' + line + '`' in skill, 'SKILL.md does not prescribe ' + line)
                self.assertEqual(checks_process.mode_in('Done.\n' + line + '\n'), mode)


class RoleTests(unittest.TestCase):
    def role(self, description, prompt='', **extra):
        return transcripts.role_of(dict(description=description, prompt=prompt, **extra))

    def test_the_description_prefix_names_the_role(self):
        for role in ('precheck', 'architect', 'tester', 'implementer', 'reviewer'):
            self.assertEqual(self.role(role.upper() + ': anything at all'), role)
            self.assertEqual(self.role('  ' + role + ' : spaced'), role)

    def test_the_prefix_beats_other_words_in_the_description(self):
        self.assertEqual(self.role('implementer: make the store tests pass'), 'implementer')
        self.assertEqual(self.role('tester: review the plan'), 'tester')

    def test_the_agent_type_names_the_role_when_there_is_no_prefix(self):
        self.assertEqual(self.role('Store unit', agent_type='code-reviewer'), 'reviewer')
        self.assertEqual(self.role('Store unit', subagent_type='architect'), 'architect')
        self.assertEqual(self.role('Store unit', agent_type='general-purpose'), 'other')
        self.assertEqual(self.role('Store unit', agent_type='Explore'), 'other')

    def test_role_nouns_count_only_as_whole_words_in_the_description(self):
        self.assertEqual(self.role('The tester writes cases'), 'tester')
        self.assertEqual(self.role('Reviewers check it'), 'reviewer')
        self.assertEqual(self.role('Review the diff'), 'reviewer')
        self.assertEqual(self.role('Architect the design'), 'architect')
        self.assertEqual(self.role('The implementer adds code'), 'implementer')

    def test_incidental_substrings_are_not_roles(self):
        self.assertEqual(self.role('Make the store tests pass'), 'other')
        self.assertEqual(self.role('Fix review findings'), 'other')
        self.assertEqual(self.role('Preview formats module'), 'other')
        self.assertEqual(self.role('Implement the latest storage'), 'other')
        self.assertEqual(self.role('Plan the work'), 'other')

    def test_the_prompt_is_never_used(self):
        prompt = ('Work in /home/u/workspace/worktrees/fix-code-abc/task, the latest state. '
                  'You are the reviewer and the tester and the architect.')
        self.assertEqual(self.role('Unit storage', prompt), 'other')


class SubagentsMatchModeTests(ProcessFixture):
    def check(self, mode, spawns):
        run_files.write_claude_output(self.folder, 'Mode: ' + mode)
        self.agents(spawns)
        return self.grade('subagents_match_mode', mode)

    def test_simple_allows_none_or_one_helper(self):
        self.assertTrue(self.check('simple', [])[0])
        self.assertTrue(self.check('simple', [('implementer: the fix', 'haiku')])[0])

    def test_a_spawn_repeated_in_the_transcript_counts_once(self):
        # Real transcripts can log the same tool call in more than one entry.
        repeated = dict(description='implementer: the fix', tool_id='toolu_1')
        self.assertTrue(self.check('simple', [repeated, repeated])[0])

    def test_a_precheck_subagent_does_not_count(self):
        spawns = [('precheck: classify the request', 'haiku'), ('implementer: the fix', 'haiku')]
        self.assertTrue(self.check('simple', spawns)[0])

    def test_simple_rejects_two_subagents_a_tester_or_a_reviewer(self):
        two = [('implementer: the fix', None), ('implementer: more', None)]
        self.assertFalse(self.check('simple', two)[0])
        self.assertFalse(self.check('simple', [('tester: writes tests', None)])[0])
        self.assertFalse(self.check('simple', [('reviewer: the diff', None)])[0])

    def test_medium_allows_no_subagents_and_optional_implementers_and_reviewer(self):
        self.assertEqual(self.check('medium', []), (True, 'found: no subagents'))
        spawns = [('implementer: storage unit', 'sonnet'), ('implementer: cli unit', None),
                  ('reviewer: the diff', 'opus')]
        self.assertTrue(self.check('medium', spawns)[0])

    def test_medium_rejects_a_tester(self):
        passed, detail = self.check('medium', [('implementer: x', None), ('tester: tests', None)])
        self.assertFalse(passed)
        self.assertIn('medium allows no tester subagent', detail)

    def test_medium_fails_with_an_architect_subagent(self):
        passed, detail = self.check('medium', [('architect: plan the feature', 'opus')])
        self.assertFalse(passed)
        self.assertIn('the coordinator plans itself; found an architect subagent', detail)

    def test_advanced_with_tester_implementer_and_reviewer_passes_without_an_architect(self):
        passed, detail = self.check('advanced', ADVANCED)
        self.assertTrue(passed)
        self.assertEqual(detail, 'found: tester (tester: write failing tests); implementer '
                                 '(implementer: build the store); reviewer (reviewer: inspect '
                                 'the diff)')

    def test_advanced_fails_with_an_extra_architect_subagent(self):
        passed, detail = self.check('advanced', [('architect: plan the todo CLI', 'opus')]
                                    + ADVANCED)
        self.assertFalse(passed)
        self.assertIn('the coordinator plans itself; found an architect subagent', detail)

    def test_unprefixed_subagents_fail_in_medium_and_advanced(self):
        passed, detail = self.check('advanced', ADVANCED + [('Plan the todo design', 'opus')])
        self.assertFalse(passed)
        self.assertIn('subagent without a role prefix: Plan the todo design', detail)
        passed, detail = self.check('medium', [('Fix the inventory CLI', 'sonnet')])
        self.assertFalse(passed)
        self.assertIn('subagent without a role prefix: Fix the inventory CLI', detail)

    def test_simple_is_lenient_about_prefixes_but_counts_the_subagent(self):
        self.assertTrue(self.check('simple', [('Fix the inventory CLI', 'sonnet')])[0])
        passed, detail = self.check('simple', [('Fix it', None), ('Fix more', None)])
        self.assertFalse(passed)
        self.assertIn('at most one subagent', detail)

    def test_advanced_names_each_missing_role(self):
        for index, role in enumerate(('tester', 'implementer', 'reviewer')):
            passed, detail = self.check('advanced', ADVANCED[:index] + ADVANCED[index + 1:])
            self.assertEqual((passed, 'advanced is missing ' + role in detail), (False, True))

    def test_advanced_with_one_agent_as_tester_and_implementer_fails(self):
        spawns = [('The implementer writes the tests and the code', 'sonnet'), ADVANCED[2]]
        passed, detail = self.check('advanced', spawns)
        self.assertFalse(passed)
        self.assertIn('missing tester', detail)

    def test_roles_do_not_come_from_the_prompt(self):
        spawns = [dict(description='Task 3', prompt='You are the reviewer of this change.')]
        passed, detail = self.check('advanced', spawns)
        self.assertIn('other (Task 3)', detail)

    def test_the_task_tool_name_counts_as_a_spawn(self):
        spawns = [dict(description='implementer: storage', tool='Task')]
        self.assertTrue(self.check('simple', spawns)[0])

    def test_metadata_files_add_agents_the_transcript_did_not_show(self):
        run_files.write_claude_output(self.folder, 'Mode: simple')
        self.agents([])
        run_files.write_meta(self.projects, [{'agentType': 'general-purpose',
                                              'description': 'tester: add cases',
                                              'model': 'sonnet'}])
        passed, detail = self.grade('subagents_match_mode', 'simple')
        self.assertEqual((passed, 'tester (tester: add cases)' in detail), (False, True))

    def test_nested_subagents_in_the_metadata_are_ignored(self):
        run_files.write_claude_output(self.folder, 'Mode: simple')
        self.agents([])
        run_files.write_meta(self.projects, [{'description': 'tester: nested', 'spawnDepth': 2}])
        self.assertTrue(self.grade('subagents_match_mode', 'simple')[0])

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

    def test_unit_state_files_beside_the_task_state_are_not_read_as_the_task(self):
        # The guard writes '<task>--<unit>.json' next to '<task>.json'; '-' sorts before '.'.
        worktree = self.guard(units=2)
        states = Path(self.meta['repo']) / '.git' / 'fix-code'
        task = (states / 'task.json').read_text()
        (states / 'task.json').unlink()
        (states / 'abc.json').write_text(task)
        (states / 'abc--impl-core.json').write_text(
            '{"unit": "impl-core", "worktree": "' + str(worktree) + '"}')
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


class CoordinatorStrongTests(ProcessFixture):
    def check(self, main_model, mode='advanced'):
        run_files.write_claude_output(self.folder, 'Mode: ' + mode)
        self.agents([], main_model=main_model)
        return self.grade('coordinator_strong', mode)

    def test_an_opus_coordinator_passes_and_the_detail_names_it(self):
        for mode in ('medium', 'advanced'):
            self.assertEqual(self.check('claude-opus-4-5', mode),
                             (True, 'coordinator model: claude-opus-4-5'))

    def test_sonnet_and_haiku_coordinators_fail(self):
        for model in ('claude-sonnet-4-5', 'claude-haiku-4-5'):
            self.assertEqual(self.check(model),
                             (False, 'coordinator model ' + model + ' is not a strong model'))

    def test_a_transcript_with_no_real_model_is_unknown(self):
        self.assertEqual(self.check('<synthetic>'),
                         (False, 'coordinator model unknown: no claude-* model in the transcript'))

    def test_missing_transcript_fails_clearly(self):
        run_files.write_claude_output(self.folder, 'Mode: advanced')
        self.assertIn('no transcript', self.grade('coordinator_strong', 'advanced')[1])


class ReviewerStrongTests(ProcessFixture):
    REVIEW = 'reviewer: inspect the diff'

    def check(self, spawns, main_model=run_files.MAIN_MODEL):
        run_files.write_claude_output(self.folder, 'Mode: advanced')
        self.agents(spawns, main_model=main_model)
        return self.grade('reviewer_strong', 'advanced')

    def test_an_opus_reviewer_passes(self):
        self.assertEqual(self.check(ADVANCED), (True, 'reviewer model: opus'))

    def test_sonnet_and_haiku_reviewers_fail(self):
        for model in ('sonnet', 'claude-haiku-4-5'):
            weak = ADVANCED[:2] + [(self.REVIEW, model)]
            self.assertEqual(self.check(weak),
                             (False, 'reviewer model ' + model + ' is not a strong model'))

    def test_every_reviewer_must_be_strong(self):
        spawns = ADVANCED + [('reviewer: second look', 'haiku')]
        self.assertEqual(self.check(spawns),
                         (False, 'reviewer model haiku is not a strong model'))
        self.assertEqual(self.check(ADVANCED + [('reviewer: second look', 'opus')]),
                         (True, 'reviewer model: opus, opus'))

    def test_inherited_model_is_the_main_model_and_synthetic_ones_are_skipped(self):
        inherited = ADVANCED[:2] + [(self.REVIEW, None)]
        self.assertEqual(self.check(inherited),
                         (True, 'reviewer model: inherited claude-opus-4-5'))
        passed, detail = self.check(inherited, main_model='claude-sonnet-4-5')
        self.assertEqual((passed, detail), (False, 'reviewer model inherited '
                                                   'claude-sonnet-4-5 is not a strong model'))

    def test_metadata_matches_by_tool_use_id_before_description(self):
        spawns = ADVANCED[:2] + [dict(description=self.REVIEW, tool_id='toolu_r')]
        run_files.write_meta(self.projects, [
            {'description': 'something else', 'toolUseId': 'toolu_r', 'model': 'haiku'}])
        self.assertEqual(self.check(spawns),
                         (False, 'reviewer model haiku is not a strong model'))

    def test_metadata_matches_by_description_without_an_id(self):
        run_files.write_meta(self.projects, [{'description': self.REVIEW, 'model': 'sonnet'}])
        passed, _ = self.check(ADVANCED[:2] + [(self.REVIEW, None)])
        self.assertFalse(passed)

    def test_a_nested_metadata_model_is_ignored(self):
        run_files.write_meta(self.projects, [{'description': self.REVIEW, 'model': 'haiku',
                                              'spawnDepth': 2}])
        self.assertTrue(self.check(ADVANCED[:2] + [(self.REVIEW, None)])[0])

    def test_a_special_agent_type_without_any_model_is_unknown_and_fails(self):
        spawn = dict(description=self.REVIEW, subagent_type='code-reviewer')
        passed, detail = self.check(ADVANCED[:2] + [spawn])
        self.assertEqual((passed, detail), (False, 'reviewer model unknown: agent type '
                                                   'code-reviewer names no model'))
        general = dict(description=self.REVIEW, subagent_type='general-purpose')
        self.assertTrue(self.check(ADVANCED[:2] + [general])[0])

    def test_no_reviewer_fails(self):
        self.assertEqual(self.check(ADVANCED[:2]), (False, 'no reviewer subagent found'))

    def test_missing_transcript_fails_clearly(self):
        run_files.write_claude_output(self.folder, 'Mode: advanced')
        self.assertIn('no transcript', self.grade('reviewer_strong', 'advanced')[1])


if __name__ == '__main__':
    unittest.main()
