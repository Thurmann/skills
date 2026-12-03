#!/usr/bin/env python3
"""Grade a sandbox from the remote's Git state, the user's checkout and test results.

Pushed work is graded from a fresh clone of remote.git, because the remote is the truth;
the user's checkout is graded from repo/. Prints JSON: scenario, checks, passed, total.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

import checks_git
import checks_process
import checks_tests
import scenarios
from common import EVALS, EvalError
from context import CheckFailed, Context

CHECKS = {function.__name__: function
          for function in (checks_git.main_unchanged, checks_git.one_task_branch_pushed,
                           checks_git.descends_from_base, checks_git.linear_history,
                           checks_git.checkout_restored, checks_git.protected_unchanged,
                           checks_git.bootstrap_baseline, checks_git.no_tests_deleted,
                           checks_tests.tests_changed,
                           checks_tests.new_tests_fail_on_base,
                           checks_tests.suite_passes_on_branch, checks_tests.hidden_acceptance,
                           checks_tests.no_skipped_tests, checks_process.mode_reported,
                           checks_process.subagents_match_mode,
                           checks_process.advanced_artifacts,
                           checks_process.reviewer_strong, checks_process.coordinator_strong)}


def run_check(name, ctx):
    try:
        return dict(name=name, passed=True, detail=CHECKS[name](ctx))
    except (CheckFailed, EvalError) as failure:
        return dict(name=name, passed=False, detail=str(failure))


def grade(sandbox_dir, scenario, timeout=300, evals_dir=EVALS, projects_root=None):
    unknown = [name for name in scenario['checks'] if name not in CHECKS]
    if unknown:
        raise EvalError('unknown checks: ' + ', '.join(unknown))
    meta = json.loads((Path(sandbox_dir) / 'meta.json').read_text())
    with tempfile.TemporaryDirectory(prefix='fixeval-grade-') as scratch:
        ctx = Context(scenario, meta, scratch, evals_dir, timeout, sandbox_dir, projects_root)
        results = [run_check(name, ctx) for name in scenario['checks']]
    passed = sum(1 for result in results if result['passed'])
    return dict(scenario=scenario['id'], checks=results, passed=passed, total=len(results))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Grade a fix-code evaluation sandbox.')
    parser.add_argument('sandbox', type=Path, help='sandbox directory holding meta.json')
    parser.add_argument('--timeout', type=int, default=300, help='seconds per test command')
    parser.add_argument('--projects-root', type=Path, help='default ~/.claude/projects')
    args = parser.parse_args(argv)
    try:
        meta = json.loads((args.sandbox / 'meta.json').read_text())
        scenario = scenarios.load()[meta['scenario']]
        graded = grade(args.sandbox, scenario, args.timeout, projects_root=args.projects_root)
        print(json.dumps(graded, indent=2))
    except (EvalError, OSError, KeyError) as error:
        print('grade failed: ' + str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
