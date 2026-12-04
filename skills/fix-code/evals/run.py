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
BUDGET_STOP = 'error_max_budget_usd'
DEFAULT_MODEL = 'opus'
BYPASS_WARNING = ('Refusing to run: this executes the agent with permissions bypassed inside '
                  'temporary sandboxes and spends real budget. Re-run with --confirm-bypass.')


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--scenario', action='append', help='scenario id; repeat; default all')
    parser.add_argument('--variant', choices=['skill', 'baseline'], default='skill')
    parser.add_argument('--model', default=DEFAULT_MODEL,
                        help='the coordinator needs an architect-class model (default opus)')
    parser.add_argument('--implementer-model')
    parser.add_argument('--runs', type=run_count, default=1)
    parser.add_argument('--budget-usd', type=budget_usd, default=2.0)
    parser.add_argument('--timeout-min', type=minutes, default=30.0)
    parser.add_argument('--keep', action='store_true', help='keep sandboxes for inspection')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--skill-dir', type=Path, default=DEFAULT_SKILL_DIR)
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


def make_plugin(plugin_dir, skill_dir):
    """A throwaway plugin holding a copy of the skill under test.

    A copy, not a symlink: Claude Code (2.1.331) does not load a plugin skill whose
    directory is a symlink, so the run would silently fall back to no skill.
    """
    (plugin_dir / '.claude-plugin').mkdir(parents=True)
    (plugin_dir / '.claude-plugin' / 'plugin.json').write_text(json.dumps(PLUGIN_JSON) + '\n')
    (plugin_dir / 'skills').mkdir()
    target = plugin_dir / 'skills' / 'fix-code'
    shutil.copytree(skill_dir, target, ignore=shutil.ignore_patterns('__pycache__', 'results'))


def parse_claude_output(text):
    """claude's JSON result as a dict, or None when the output is not a JSON object."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def claude_failure(output, exit_code, timed_out):
    """A short reason when claude failed for infrastructure reasons, else None.

    A timeout, a budget stop, and a non-zero exit with valid non-error JSON are scored runs.
    """
    if timed_out:
        return None
    if output is None:
        return 'claude produced no JSON output'
    if output.get('subtype') == BUDGET_STOP or not output.get('is_error'):
        return None
    text = ' '.join(str(output.get('result') or 'no result').split())
    return 'claude error: ' + (text[:80] + '\u2026' if len(text) > 80 else text)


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
        return None, None, True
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
        make_plugin(plugin_dir, args.skill_dir)
    prompt = prompts.build_prompt(scenario, args.variant, meta['remote'], args.implementer_model)
    command = prompts.build_command(prompt, args.variant, args.budget_usd, args.model,
                                    plugin_dir, args.claude_bin)
    # Chosen here, not read from claude's output, so a run killed by the timeout (which
    # prints no JSON) still names its transcript for the transcript-based checks.
    session_id = str(uuid.uuid4())
    command += ['--session-id', session_id]
    started = time.monotonic()
    parsed, exit_code, timed_out = run_claude(command, meta['repo'], args.timeout_min)
    output = dict(parsed or {})
    output.setdefault('session_id', session_id)
    record.update(minutes=round((time.monotonic() - started) / 60, 2), exit_code=exit_code,
                  timed_out=timed_out, cost_usd=output.get('total_cost_usd'),
                  duration_ms=output.get('duration_ms'), num_turns=output.get('num_turns'),
                  is_error=output.get('is_error'), session_id=output.get('session_id'),
                  subtype=output.get('subtype'))
    (sandbox_dir / 'claude-output.json').write_text(json.dumps(output) + '\n')
    graded = grade.grade(sandbox_dir, scenario, projects_root=args.projects_root)
    record.update(checks=graded['checks'], passed=graded['passed'], total=graded['total'])
    failure = claude_failure(parsed, exit_code, timed_out)
    if failure:  # The checks stay for inspection, but the run is not a score.
        record['error'] = failure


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
    cost = '-' if record['cost_usd'] is None else '{:.2f}'.format(record['cost_usd'])
    return [record['scenario'], record['variant'], models,
            'error' if 'error' in record else str(record['passed']) + '/' + str(record['total']),
            cost,
            str(record['minutes'])]


def print_table(records):
    rows = [['scenario', 'variant', 'model/impl', 'checks', 'cost$', 'min']]
    rows += [summary_row(record) for record in records]
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    for row in rows:
        print('  '.join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())
    for record in records:
        if 'error' in record:
            print('error: {} / {} run {}: {}'.format(record['scenario'], record['variant'],
                                                    record['run'], record['error']))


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
