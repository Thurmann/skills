#!/usr/bin/env python3
"""Check that summarize.py groups result records and averages them."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import summarize  # noqa: E402

HEADER = ('| scenario | variant | model | implementer_model | runs | checks | pass rate '
          '| cost USD | minutes | budget stops | timeouts | errors |')


def record(passed, total=11, cost=0.1, minutes=2.0, **extra):
    base = {'scenario': 'simple-bug', 'variant': 'skill', 'model': None,
            'implementer_model': None, 'passed': passed, 'total': total,
            'cost_usd': cost, 'minutes': minutes}
    base.update(extra)
    return base


class SummarizeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, relative, records):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(json.dumps(item) + '\n' for item in records))
        return path

    def summary(self, *paths):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = summarize.main([str(path) for path in paths])
        self.assertEqual(code, 0)
        return out.getvalue().splitlines()

    def test_groups_runs_and_averages_each_group(self):
        path = self.write('a.jsonl', [record(11), record(10, cost=0.2, minutes=4.0),
                                      record(3, variant='baseline', cost=0.5, minutes=1.0)])
        lines = self.summary(path)
        self.assertEqual(lines[0], HEADER)
        self.assertEqual(lines[2], '| simple-bug | baseline | default | - | 1 | 3/11 | 0% '
                                   '| 0.50 | 1.00 | 0 | 0 | 0 |')
        self.assertEqual(lines[3], '| simple-bug | skill | default | - | 2 | 10.5/11 | 50% '
                                   '| 0.15 | 3.00 | 0 | 0 | 0 |')
        self.assertEqual(lines[-1], 'Total: 3 runs, $0.80')

    def test_models_split_groups(self):
        path = self.write('a.jsonl', [record(11, model='opus', implementer_model='haiku'),
                                      record(11, model='sonnet')])
        lines = self.summary(path)
        self.assertEqual(lines[2], '| simple-bug | skill | opus | haiku | 1 | 11/11 | 100% '
                                   '| 0.10 | 2.00 | 0 | 0 | 0 |')
        self.assertEqual(lines[3], '| simple-bug | skill | sonnet | - | 1 | 11/11 | 100% '
                                   '| 0.10 | 2.00 | 0 | 0 | 0 |')

    def test_errored_runs_are_counted_but_left_out_of_every_average(self):
        usage_limit = record(1, total=10, cost=0.5, minutes=9.0, error='claude error: limit')
        path = self.write('a.jsonl', [record(11), record(10, cost=0.2, minutes=4.0),
                                      usage_limit])
        lines = self.summary(path)
        self.assertEqual(lines[2], '| simple-bug | skill | default | - | 3 (1 errored) | 10.5/11 '
                                   '| 50% | 0.15 | 3.00 | 0 | 0 | 1 |')
        self.assertEqual(lines[-1], 'Total: 3 runs, $0.80')

    def test_an_errored_run_without_cost_adds_nothing(self):
        path = self.write('a.jsonl', [
            record(11), {'scenario': 'simple-bug', 'variant': 'skill', 'error': 'OSError: x'}])
        lines = self.summary(path)
        self.assertEqual(lines[2], '| simple-bug | skill | default | - | 2 (1 errored) | 11/11 '
                                   '| 100% | 0.10 | 2.00 | 0 | 0 | 1 |')
        self.assertEqual(lines[-1], 'Total: 2 runs, $0.10')

    def test_a_group_of_only_errored_runs_shows_dashes(self):
        path = self.write('a.jsonl', [{'scenario': 's', 'variant': 'skill', 'error': 'x'}])
        self.assertEqual(self.summary(path)[2],
                         '| s | skill | default | - | 1 (1 errored) | - | - | - | - | 0 | 0 | 1 |')

    def test_a_budget_stop_is_a_scored_run_not_an_error(self):
        stopped = record(2, subtype='error_max_budget_usd', is_error=True)
        lines = self.summary(self.write('a.jsonl', [stopped]))
        self.assertEqual(lines[2], '| simple-bug | skill | default | - | 1 | 2/11 | 0% '
                                   '| 0.10 | 2.00 | 1 | 0 | 0 |')

    def test_directories_are_searched_recursively_for_jsonl(self):
        self.write('x/a.jsonl', [record(11)])
        self.write('x/y/b.jsonl', [record(11)])
        (self.root / 'x' / 'note.txt').write_text('ignored')
        lines = self.summary(self.root)
        self.assertEqual(lines[2], '| simple-bug | skill | default | - | 2 | 11/11 | 100% '
                                   '| 0.10 | 2.00 | 0 | 0 | 0 |')

    def test_budget_stopped_runs_are_counted(self):
        path = self.write('a.jsonl', [record(2, subtype='error_max_budget_usd', is_error=True),
                                      record(11, subtype='success'), record(11)])
        self.assertEqual(self.summary(path)[2], '| simple-bug | skill | default | - | 3 | 8/11 '
                                                '| 67% | 0.10 | 2.00 | 1 | 0 | 0 |')

    def test_timeouts_are_scored_failures_in_the_pass_rate_and_counted(self):
        runs = [record(11), record(11)] + [record(3, timed_out=True, minutes=40.0)] * 3
        lines = self.summary(self.write('a.jsonl', runs))
        self.assertEqual(lines[2], '| simple-bug | skill | default | - | 5 | 6.2/11 | 40% '
                                   '| 0.10 | 24.80 | 0 | 3 | 0 |')

    def test_missing_path_prints_no_results_and_exits_0(self):
        self.assertEqual(self.summary(self.root / 'nonexistent'), ['No eval results found.'])

    def test_empty_directory_prints_no_results(self):
        self.assertEqual(self.summary(self.root), ['No eval results found.'])

    def test_malformed_line_is_skipped_with_a_warning(self):
        path = self.root / 'bad.jsonl'
        path.write_text(json.dumps(record(11)) + '\n{oops\n')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            lines = self.summary(path)
        self.assertEqual(lines[-1], 'Total: 1 runs, $0.10')
        self.assertEqual(err.getvalue(), 'warning: skipping invalid JSON at ' + str(path)
                         + ':2\n')


if __name__ == '__main__':
    unittest.main()
