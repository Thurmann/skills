"""Load the scenario definitions."""
import json

from common import EVALS, EvalError

REQUIRED = ('id', 'prompt', 'fixture', 'test_command', 'test_globs', 'checks', 'expect_mode')
MODES = ('simple', 'medium', 'advanced')


def load(path=None):
    """Return scenarios keyed by id, in file order."""
    entries = json.loads((path or EVALS / 'scenarios.json').read_text())
    found = {}
    for entry in entries:
        missing = [key for key in REQUIRED if key not in entry]
        if missing:
            raise EvalError('scenario ' + str(entry.get('id')) + ' lacks ' + ', '.join(missing))
        if entry['expect_mode'] not in MODES:
            raise EvalError('scenario ' + entry['id'] + ' has an invalid expect_mode')
        if entry['id'] in found:
            raise EvalError('duplicate scenario id ' + entry['id'])
        found[entry['id']] = entry
    return found
