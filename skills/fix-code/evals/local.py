#!/usr/bin/env python3
"""Local entry point for the fix-code evals: a dry run by default, --run to execute.

The dry run prints the planned runs, the worst-case spend and the exact run.py commands, and
creates nothing. With --run the agent really runs, with permissions bypassed, via run.py.
"""
import argparse
import json
import re
import shlex
import sys

import run
import scenarios
from common import EVALS, budget_usd, minutes, run_count

BUDGET_USD = 2.0
VARIANTS = {'skill': ['skill'], 'baseline': ['baseline'], 'both': ['skill', 'baseline']}
VERSION = re.compile(r'latest|\d+\.\d+\.\d+([-.][0-9A-Za-z.]+)?')
MATRIX_TIMEOUT_MIN = (5, 50)  # Leaves setup and grading room inside the 60-minute job.
RUN_WARNING = ('WARNING: the agent runs with bypassed permissions in your real $HOME, with your '
               'settings, hooks and memory loaded. Its task worktrees are created under '
               '~/workspace/worktrees/fixeval-*. Real model budget is spent.')


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--scenario', action='append', default=[], help='scenario id; repeat')
    parser.add_argument('--scenarios', help='comma-separated scenario ids, or all')
    parser.add_argument('--list', action='store_true', help='list the scenarios and exit')
    parser.add_argument('--variant', choices=list(VARIANTS), default='skill')
    parser.add_argument('--model', default=run.DEFAULT_MODEL, help='default opus (architect-class)')
    parser.add_argument('--implementer-model')
    parser.add_argument('--runs', type=run_count, default=1)
    parser.add_argument('--budget-usd', type=budget_usd, default=BUDGET_USD,
                        help='per-run budget cap, 0 to 50 (default 2.0)')
    parser.add_argument('--timeout-min', type=minutes)
    parser.add_argument('--keep', action='store_true')
    parser.add_argument('--copy-skill', action='store_true')
    parser.add_argument('--results', help='results file (default: a timestamped file)')
    parser.add_argument('--claude-bin', help='claude executable (for tests)')
    parser.add_argument('--matrix', action='store_true',
                        help='print the GitHub Actions matrix JSON and exit')
    parser.add_argument('--plan-summary', help='with --matrix: append a Markdown plan to a file')
    parser.add_argument('--claude-code-version', help='checked: latest or a release number')
    parser.add_argument('--run', action='store_true', help='actually execute (default: dry run)')
    return parser.parse_args(argv)


def select_ids(args, available):
    """Chosen scenario ids in request order; raises ValueError listing the valid ids."""
    asked = list(args.scenario)
    if args.scenarios:
        asked += [name.strip() for name in args.scenarios.split(',') if name.strip()]
    if not asked or 'all' in asked:
        return list(available)
    unknown = [name for name in asked if name not in available]
    if unknown:
        raise ValueError('Unknown scenario(s): ' + ', '.join(unknown)
                         + '. Valid ids: ' + ', '.join(available))
    return list(dict.fromkeys(asked))


def plan_runs(ids, variants, runs):
    return [(name, variant, number) for variant in variants for name in ids
            for number in range(1, runs + 1)]


def run_argv(args, ids, variant):
    """Arguments for run.main (and, after the script path, for the run.py command line)."""
    argv = ['--confirm-bypass']
    for name in ids:
        argv += ['--scenario', name]
    argv += ['--variant', variant, '--runs', str(args.runs), '--budget-usd', str(args.budget_usd)]
    for flag, value in (('--model', args.model), ('--implementer-model', args.implementer_model),
                        ('--timeout-min', args.timeout_min), ('--results', args.results),
                        ('--claude-bin', args.claude_bin)):
        if value is not None:
            argv += [flag, str(value)]
    return argv + (['--keep'] if args.keep else []) + (['--copy-skill'] if args.copy_skill else [])


def command_line(argv):
    return shlex.join(['python3', str(EVALS / 'run.py'), *argv])


def matrix(ids, variants, runs):
    include = [{'scenario': name, 'variant': variant, 'run': number}
               for name in ids for variant in variants for number in range(1, runs + 1)]
    return {'include': include}


def budget_warnings(args, ids, available):
    return ['Warning: {} suggests a budget of at least ${:.2f} per run (you set ${:.2f})'.format(
        name, available[name]['suggested_budget_usd'], args.budget_usd)
        for name in ids if args.budget_usd < available[name].get('suggested_budget_usd', 0)]


def plan_summary(args, ids, jobs, available):
    lines = ['### fix-code evals plan', '',
             '- Jobs: {} (scenario x variant x run)'.format(jobs),
             '- Budget per run: ${:.2f}'.format(args.budget_usd),
             '- Worst-case total spend: ${:.2f}'.format(jobs * args.budget_usd)]
    return lines + ['- ' + text for text in budget_warnings(args, ids, available)]


def plan_text(args, ids, variants, available):
    planned = plan_runs(ids, variants, args.runs)
    lines = ['Plan: {} run(s)'.format(len(planned))]
    lines += ['  {} / {} / run {}'.format(*item) for item in planned]
    lines += ['models: model={}, implementer_model={}'.format(
        args.model or 'default', args.implementer_model or 'default'),
        'Budget per run: ${:.2f}'.format(args.budget_usd),
        'Worst-case total spend: ${:.2f} ({} runs x ${:.2f})'.format(
            len(planned) * args.budget_usd, len(planned), args.budget_usd),
        *budget_warnings(args, ids, available), 'Command(s):']
    return lines + ['  ' + command_line(run_argv(args, ids, variant)) for variant in variants]


def describe(available):
    return ['{}  {}'.format(name, re.split(r'(?<=[.!?])\s', scenario['prompt'].strip())[0])
            for name, scenario in available.items()]


def execute(args, ids, variants):
    print(RUN_WARNING)
    codes = [run.main(run_argv(args, ids, variant)) for variant in variants]
    return 1 if any(codes) else 0


def check_options(args):
    """An error message for options that only matter, or are only limited, in CI."""
    if args.claude_code_version is not None and not VERSION.fullmatch(args.claude_code_version):
        return 'Invalid claude_code_version: use latest or a release such as 1.2.3'
    low, high = MATRIX_TIMEOUT_MIN
    if args.matrix and args.timeout_min is not None and not low <= args.timeout_min <= high:
        return 'timeout must be from {} to {} minutes in a matrix'.format(low, high)
    return None


def print_matrix(args, ids, variants, available):
    include = matrix(ids, variants, args.runs)
    print(json.dumps(include))
    for text in budget_warnings(args, ids, available):
        print(text, file=sys.stderr)
    if args.plan_summary:
        with open(args.plan_summary, 'a') as handle:
            handle.write('\n'.join(plan_summary(args, ids, len(include['include']),
                                                available)) + '\n')


def main(argv=None):
    args = parse_args(argv)
    available = scenarios.load()
    if args.list:
        print('\n'.join(describe(available)))
        return 0
    try:
        ids = select_ids(args, available)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    problem = check_options(args)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    variants = VARIANTS[args.variant]
    if args.matrix:
        print_matrix(args, ids, variants, available)
        return 0
    print('\n'.join(plan_text(args, ids, variants, available)))
    if not args.run:
        print('Nothing was executed. Add --run to execute.')
        return 0
    return execute(args, ids, variants)


if __name__ == '__main__':
    sys.exit(main())
