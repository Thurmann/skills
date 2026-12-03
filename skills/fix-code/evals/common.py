"""Shared helpers: Git and command execution that fail with readable errors."""
import argparse
import hashlib
import math
import os
from pathlib import Path
import subprocess

EVALS = Path(__file__).resolve().parent


MAX_BUDGET_USD = 50.0
MAX_RUNS = 10


class EvalError(Exception):
    pass


def git_env():
    """Environment without inherited GIT_* variables or user/system Git configuration."""
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    return env


def git(repo, *args, env=None, optional=False, strip=True):
    result = subprocess.run(['git', '-C', str(repo), *args], env=env or git_env(), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        if optional:
            return None
        raise EvalError('git ' + ' '.join(args[:2]) + ' failed: ' + result.stderr.strip())
    return result.stdout.strip() if strip else result.stdout


def run_command(argv, cwd, timeout):
    """Run argv; return (exit code, combined output), or (None, '') after a timeout."""
    # Bytecode files would dirty the temporary checkouts we run tests in.
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    try:
        result = subprocess.run(argv, cwd=str(cwd), env=env, text=True, timeout=timeout,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired:
        return None, ''
    except OSError as error:
        raise EvalError('cannot run ' + argv[0] + ': ' + str(error))
    return result.returncode, result.stdout


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def budget_usd(text):
    """argparse type: a finite per-run budget, above 0 and at most MAX_BUDGET_USD."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError('not a number: ' + text)
    if not math.isfinite(value) or not 0 < value <= MAX_BUDGET_USD:
        raise argparse.ArgumentTypeError('must be above 0 and at most ' + str(MAX_BUDGET_USD))
    return value


def run_count(text):
    """argparse type: a number of runs from 1 to MAX_RUNS."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError('not a whole number: ' + text)
    if not 1 <= value <= MAX_RUNS:
        raise argparse.ArgumentTypeError('must be from 1 to ' + str(MAX_RUNS))
    return value


def minutes(text):
    """argparse type: a finite number of minutes above 0."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError('not a number: ' + text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError('must be a finite number above 0')
    return value
