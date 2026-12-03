#!/usr/bin/env python3
"""Run fix-code scenarios headlessly in disposable sandboxes and grade the outcomes.

Each run executes `claude -p` with permissions bypassed inside a temporary sandbox, so it
needs --confirm-bypass and spends real model budget. One JSON line per run is appended
to the results file, and a summary table is printed.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

import grade
import prompts
import sandbox
import scenarios
from common import EVALS, EvalError, budget_usd, minutes, run_count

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
    parser.add_argument('--runs', type=run_count, default=1)
    parser.add_argument('--budget-usd', type=budget_usd, default=2.0)
    parser.add_argument('--timeout-min', type=minutes, default=30.0)
    parser.add_argument('--keep', action='store_true', help='keep sandboxes for inspection')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--skill-dir', type=Path, default=DEFAULT_SKILL_DIR)
    parser.add_argument('--copy-skill', action='store_true',
                        help='copy the skill into the plugin instead of symlinking it')
    parser.add_argument('--worktrees-root', type=Path,
                        default=Path.home() / 'workspace' / 'worktrees')
    parser.add_argument('--work-dir', help='parent of the temporary sandboxes')
    parser.add_argument('--projects-root', type=Path,
                        default=Path.home() / '.claude' / 'projects',
                        help='where claude keeps session transcripts')
    parser.add_argument('--claude-bin', default='claude')
    parser.add_argument('--confirm-bypass', action='store_true',
                        help='acknowledge that permissions are bypassed and budget is spent')
    return parser.parse_args(argv)


def make_plugin(plugin_dir, skill_dir, copy=False):
    """A throwaway plugin holding the skill under test, as a symlink or as a copy."""
    (plugin_dir / '.claude-plugin').mkdir(parents=True)
    (plugin_dir / '.claude-plugin' / 'plugin.json').write_text(json.dumps(PLUGIN_JSON) + '\n')
    (plugin_dir / 'skills').mkdir()
    target = plugin_dir / 'skills' / 'fix-code'
    if copy:
        shutil.copytree(skill_dir, target, ignore=shutil.ignore_patterns('__pycache__', 'results'))
    else:
        target.symlink_to(Path(skill_dir).resolve())


def parse_claude_output(text):
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def stop(process):
    """Kill claude's whole process group, so nothing it started keeps running or spending."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):  # Group already gone (macOS: EPERM).
        pass
    process.wait()
    for stream in (process.stdout, process.stderr):
        stream.close()


def run_claude(command, repo, timeout_min):
    # A new session keeps a terminal Ctrl-C away from claude, so we must kill it ourselves.
    process = subprocess.Popen(command, cwd=str(repo), text=True, start_new_session=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        stdout, _ = process.communicate(timeout=timeout_min * 60)
    except subprocess.TimeoutExpired:
        stop(process)
        return {}, None, True
    except BaseException:  # Including KeyboardInterrupt: never leave claude running.
        stop(process)
        raise
    stop(process)
    return parse_claude_output(stdout), process.returncode, False


def execute(args, scenario, work, record):
    """Create the sandbox, run claude in it, and grade; fills record in place."""
    sandbox_dir = work / 'sandbox'
    sandbox_dir.mkdir()
    meta = sandbox.create(scenario, sandbox_dir, uuid.uuid4().hex[:6])
    record['sandbox'] = str(sandbox_dir)
    plugin_dir = None
    if args.variant == 'skill':
        plugin_dir = work / 'plugin'
        make_plugin(plugin_dir, args.skill_dir, args.copy_skill)
    prompt = prompts.build_prompt(scenario, args.variant, meta['remote'], args.implementer_model)
    command = prompts.build_command(prompt, args.variant, args.budget_usd, args.model,
                                    plugin_dir, args.claude_bin)
    started = time.monotonic()
    output, exit_code, timed_out = run_claude(command, meta['repo'], args.timeout_min)
    record.update(minutes=round((time.monotonic() - started) / 60, 2), exit_code=exit_code,
                  timed_out=timed_out, cost_usd=output.get('total_cost_usd'),
                  duration_ms=output.get('duration_ms'), num_turns=output.get('num_turns'),
                  is_error=output.get('is_error'), session_id=output.get('session_id'),
                  subtype=output.get('subtype'))
    (sandbox_dir / 'claude-output.json').write_text(json.dumps(output) + '\n')
    graded = grade.grade(sandbox_dir, scenario, projects_root=args.projects_root)
    record.update(checks=graded['checks'], passed=graded['passed'], total=graded['total'])


def release(args, work):
    """Remove the sandbox and its task worktrees; the work dir goes even if that fails."""
    sandbox_dir = work / 'sandbox'
    if args.keep:
        print('kept sandbox: ' + str(sandbox_dir), file=sys.stderr)
        return
    try:
        if sandbox_dir.exists():
            sandbox.cleanup(sandbox_dir, args.worktrees_root)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_one(args, scenario, number):
    record = dict(timestamp=datetime.now().isoformat(timespec='seconds'),
                  scenario=scenario['id'], variant=args.variant, model=args.model,
                  implementer_model=args.implementer_model, run=number, checks=[], passed=0,
                  total=len(scenario['checks']), cost_usd=None, duration_ms=None,
                  num_turns=None, is_error=None, session_id=None, subtype=None,
                  exit_code=None, timed_out=False, minutes=0)
    expected = (EvalError, OSError, subprocess.SubprocessError, ValueError)
    work = Path(tempfile.mkdtemp(prefix='fixeval-', dir=args.work_dir)).resolve()
    try:
        try:
            execute(args, scenario, work, record)
        except expected as error:
            record['error'] = type(error).__name__ + ': ' + str(error)
    finally:  # Unexpected errors and Ctrl-C still clean up, then propagate.
        try:
            release(args, work)
        except expected as error:  # Reported beside, never instead of, the run's own error.
            record['cleanup_error'] = type(error).__name__ + ': ' + str(error)
    return record


def summary_row(record):
    models = (record['model'] or 'default') + '/' + (record['implementer_model'] or '-')
    errored = ' (error)' if 'error' in record else ''
    cost = '-' if record['cost_usd'] is None else '{:.2f}'.format(record['cost_usd'])
    return [record['scenario'], record['variant'], models,
            str(record['passed']) + '/' + str(record['total']) + errored, cost,
            str(record['minutes'])]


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
    return 1 if any('error' in record for record in records) else 0


if __name__ == '__main__':
    sys.exit(main())
