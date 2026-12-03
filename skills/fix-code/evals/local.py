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
from common import EVALS

BUDGET_USD = 2.0
VARIANTS = {'skill': ['skill'], 'baseline': ['baseline'], 'both': ['skill', 'baseline']}
RUN_WARNING = ('WARNING: the agent runs with bypassed permissions in your real $HOME, with your '
               'settings, hooks and memory loaded. Its task worktrees are created under '
               '~/workspace/worktrees/fixeval-*. Real model budget is spent.')


def positive(kind, strict):
    def parse(text):
        try:
            value = kind(text)
        except ValueError:
            raise argparse.ArgumentTypeError('not a number: ' + text)
        if value <= 0 if strict else value < 1:
            raise argparse.ArgumentTypeError('must be ' + ('> 0' if strict else '>= 1'))
        return value
    return parse


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--scenario', action='append', default=[], help='scenario id; repeat')
    parser.add_argument('--scenarios', help='comma-separated scenario ids, or all')
    parser.add_argument('--list', action='store_true', help='list the scenarios and exit')
    parser.add_argument('--variant', choices=list(VARIANTS), default='skill')
    parser.add_argument('--model')
    parser.add_argument('--implementer-model')
    parser.add_argument('--runs', type=positive(int, False), default=1)
    parser.add_argument('--budget-usd', type=positive(float, True), default=BUDGET_USD,
                        help='per-run budget cap (default 2.0)')
    parser.add_argument('--timeout-min', type=float)
    parser.add_argument('--keep', action='store_true')
    parser.add_argument('--copy-skill', action='store_true')
    parser.add_argument('--results', help='results file (default: a timestamped file)')
    parser.add_argument('--claude-bin', help='claude executable (for tests)')
    parser.add_argument('--matrix', action='store_true',
                        help='print the GitHub Actions matrix JSON and exit')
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


def matrix(ids, variants):
    return {'include': [{'scenario': name, 'variant': variant}
                        for name in ids for variant in variants]}


def budget_warnings(args, ids, available):
    return ['Warning: {} suggests a budget of at least ${:.2f} per run (you set ${:.2f})'.format(
        name, available[name]['suggested_budget_usd'], args.budget_usd)
        for name in ids if args.budget_usd < available[name].get('suggested_budget_usd', 0)]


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
    variants = VARIANTS[args.variant]
    if args.matrix:
        print(json.dumps(matrix(ids, variants)))
        return 0
    print('\n'.join(plan_text(args, ids, variants, available)))
    if not args.run:
        print('Nothing was executed. Add --run to execute.')
        return 0
    return execute(args, ids, variants)


if __name__ == '__main__':
    sys.exit(main())
