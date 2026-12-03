#!/usr/bin/env python3
"""Run fix-code scenarios headlessly in disposable sandboxes and grade the outcomes.

Each run executes `claude -p` with permissions bypassed inside a temporary sandbox, so it
needs --confirm-bypass and spends real model budget. One JSON line per run is appended
to the results file, and a summary table is printed.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import grade
import prompts
import sandbox
import scenarios
from common import EVALS

DEFAULT_SKILL_DIR = EVALS.parent
PLUGIN_JSON = {'name': 'fixeval', 'version': '0.0.0', 'description': 'fix-code under evaluation'}
BYPASS_WARNING = ('Refusing to run: this executes the agent with permissions bypassed inside '
                  'temporary sandboxes and spends real budget. Re-run with --confirm-bypass.')


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--scenario', action='append', help='scenario id; repeat; default all')
    parser.add_argument('--variant', choices=['skill', 'baseline'], default='skill')
    parser.add_argument('--model')
    parser.add_argument('--implementer-model')
    parser.add_argument('--runs', type=int, default=1)
    parser.add_argument('--budget-usd', type=float, default=5.0)
    parser.add_argument('--timeout-min', type=float, default=30.0)
    parser.add_argument('--keep', action='store_true', help='keep sandboxes for inspection')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--skill-dir', type=Path, default=DEFAULT_SKILL_DIR)
    parser.add_argument('--worktrees-root', type=Path,
                        default=Path.home() / 'workspace' / 'worktrees')
    parser.add_argument('--work-dir', help='parent of the temporary sandboxes')
    parser.add_argument('--claude-bin', default='claude')
    parser.add_argument('--confirm-bypass', action='store_true',
                        help='acknowledge that permissions are bypassed and budget is spent')
    return parser.parse_args(argv)


def make_plugin(plugin_dir, skill_dir):
    """A throwaway plugin whose fix-code skill is a symlink to the skill under test."""
    (plugin_dir / '.claude-plugin').mkdir(parents=True)
    (plugin_dir / '.claude-plugin' / 'plugin.json').write_text(json.dumps(PLUGIN_JSON) + '\n')
    (plugin_dir / 'skills').mkdir()
    (plugin_dir / 'skills' / 'fix-code').symlink_to(Path(skill_dir).resolve())


def parse_claude_output(text):
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def run_claude(command, repo, timeout_min):
    try:
        done = subprocess.run(command, cwd=str(repo), text=True, timeout=timeout_min * 60,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        return {}, None, True
    return parse_claude_output(done.stdout), done.returncode, False


def run_one(args, scenario, number):
    work = Path(tempfile.mkdtemp(prefix='fixeval-', dir=args.work_dir)).resolve()
    sandbox_dir = work / 'sandbox'
    sandbox_dir.mkdir()
    meta = sandbox.create(scenario, sandbox_dir, uuid.uuid4().hex[:6])
    plugin_dir = None
    if args.variant == 'skill':
        plugin_dir = work / 'plugin'
        make_plugin(plugin_dir, args.skill_dir)
    prompt = prompts.build_prompt(scenario, args.variant, meta['remote'], args.implementer_model)
    command = prompts.build_command(prompt, args.variant, args.budget_usd, args.model,
                                    plugin_dir, args.claude_bin)
    started = time.monotonic()
    output, exit_code, timed_out = run_claude(command, meta['repo'], args.timeout_min)
    minutes = round((time.monotonic() - started) / 60, 2)
    try:
        graded = grade.grade(sandbox_dir, scenario)
    finally:  # A grading crash must not leave sandboxes or task worktrees behind.
        if args.keep:
            print('kept sandbox: ' + str(sandbox_dir), file=sys.stderr)
        else:
            sandbox.cleanup(sandbox_dir, args.worktrees_root)
            shutil.rmtree(work, ignore_errors=True)
    return dict(timestamp=datetime.now().isoformat(timespec='seconds'), scenario=scenario['id'],
                variant=args.variant, model=args.model, implementer_model=args.implementer_model,
                run=number, checks=graded['checks'], passed=graded['passed'],
                total=graded['total'], cost_usd=output.get('total_cost_usd'),
                duration_ms=output.get('duration_ms'), num_turns=output.get('num_turns'),
                is_error=output.get('is_error'), exit_code=exit_code, timed_out=timed_out,
                minutes=minutes)


def summary_row(record):
    models = (record['model'] or 'default') + '/' + (record['implementer_model'] or '-')
    cost = '-' if record['cost_usd'] is None else '{:.2f}'.format(record['cost_usd'])
    return [record['scenario'], record['variant'], models,
            str(record['passed']) + '/' + str(record['total']), cost, str(record['minutes'])]


def print_table(records):
    rows = [['scenario', 'variant', 'model/impl', 'checks', 'cost$', 'min']]
    rows += [summary_row(record) for record in records]
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    for row in rows:
        print('  '.join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def main(argv=None):
    args = parse_args(argv)
    if not args.confirm_bypass:
        print(BYPASS_WARNING, file=sys.stderr)
        return 2
    available = scenarios.load()
    unknown = [name for name in args.scenario or [] if name not in available]
    if unknown:
        print('Unknown scenario(s): ' + ', '.join(unknown), file=sys.stderr)
        return 2
    chosen = [available[name] for name in args.scenario] if args.scenario else available.values()
    results = args.results or EVALS / 'results' / (datetime.now().strftime('%Y%m%d-%H%M%S')
                                                   + '.jsonl')
    results.parent.mkdir(parents=True, exist_ok=True)
    records = []
    for scenario in chosen:
        for number in range(1, args.runs + 1):
            record = run_one(args, scenario, number)
            with open(results, 'a') as handle:
                handle.write(json.dumps(record) + '\n')
            records.append(record)
    print_table(records)
    print('results: ' + str(results))
    return 0


if __name__ == '__main__':
    sys.exit(main())
