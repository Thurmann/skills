#!/usr/bin/env python3
"""Summarize eval result files (JSONL) as a Markdown table, grouped by scenario and models."""
import argparse
import json
from pathlib import Path
import sys

BUDGET_STOP = 'error_max_budget_usd'
COLUMNS = ['scenario', 'variant', 'model', 'implementer_model', 'runs', 'checks', 'pass rate',
           'cost USD', 'minutes', 'budget stops', 'timeouts', 'errors']


def result_files(paths):
    files = []
    for path in map(Path, paths):
        if path.is_dir():
            files += sorted(path.rglob('*.jsonl'))
        elif path.is_file():
            files.append(path)
    return files


def add_record(records, line, where):
    try:
        record = json.loads(line)
    except ValueError:
        print('warning: skipping invalid JSON at ' + where, file=sys.stderr)
        return
    if isinstance(record, dict):
        records.append(record)


def load_records(paths):
    records = []
    for file in result_files(paths):
        for number, line in enumerate(file.read_text().splitlines(), 1):
            if line.strip():
                add_record(records, line, '{}:{}'.format(file, number))
    return records


def group_key(record):
    return (record.get('scenario', '?'), record.get('variant', '?'),
            record.get('model') or 'default', record.get('implementer_model') or '-')


def mean(values):
    return sum(values) / len(values) if values else None


def fmt(value, template):
    return '-' if value is None else template.format(value)


def is_pass(record):
    return 'error' not in record and record.get('total', 0) > 0 \
        and record.get('passed') == record.get('total')


def group_row(key, records):
    """One table row; errored runs count as runs and errors but not in any average."""
    scored = [record for record in records if 'error' not in record]
    errored = len(records) - len(scored)
    runs = str(len(records)) + (' ({} errored)'.format(errored) if errored else '')
    costs = [record['cost_usd'] for record in scored if record.get('cost_usd') is not None]
    checks = rate = None
    if scored:
        total = max(record.get('total', 0) for record in scored)
        checks = '{:g}/{}'.format(round(mean([r.get('passed', 0) for r in scored]), 1), total)
        rate = 100 * sum(map(is_pass, scored)) / len(scored)
    return [*key, runs, checks or '-', fmt(rate, '{:.0f}%'), fmt(mean(costs), '{:.2f}'),
            fmt(mean([r['minutes'] for r in scored if 'minutes' in r]), '{:.2f}'),
            str(sum(record.get('subtype') == BUDGET_STOP for record in records)),
            str(sum(bool(record.get('timed_out')) for record in records)), str(errored)]


def render(records):
    groups = {}
    for record in records:
        groups.setdefault(group_key(record), []).append(record)
    rows = [group_row(key, groups[key]) for key in sorted(groups)]
    lines = ['| ' + ' | '.join(COLUMNS) + ' |', '| ' + ' | '.join('---' for _ in COLUMNS) + ' |']
    lines += ['| ' + ' | '.join(row) + ' |' for row in rows]
    cost = sum(record.get('cost_usd') or 0 for record in records)
    return lines + ['', 'Total: {} runs, ${:.2f}'.format(len(records), cost)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('paths', nargs='+', help='JSONL file, or directory searched recursively')
    args = parser.parse_args(argv)
    records = load_records(args.paths)
    print('\n'.join(render(records)) if records else 'No eval results found.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
