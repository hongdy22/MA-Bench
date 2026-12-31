"""Read declared raw metrics from legacy grader outputs without renaming their payloads."""
import json
import math
from pathlib import Path

SOURCES = ('reward', 'details')


def extract(fields, rewards, details):
    out = {}
    for name, address in fields.items():
        try:
            source, pointer = address.split(':', 1)
            if source not in SOURCES:
                raise ValueError(f'unknown source {source!r}')
        except (AttributeError, ValueError) as exc:
            # A malformed declaration is this trial's recorded error, never a crash.
            out[name] = None
            out.setdefault('_errors', {})[name] = f'malformed metric address {address!r}: {exc}'
            continue
        value = {'reward': rewards, 'details': details}[source]
        try:
            for part in pointer.lstrip('/').split('/'):
                part = part.replace('~1', '/').replace('~0', '~')
                value = value[int(part)] if isinstance(value, list) else value[part]
            # Booleans are permitted as validity masks, not silently string-coerced.
            out[name] = int(value) if isinstance(value, bool) else (
                value if isinstance(value, (int, float)) and math.isfinite(value) else None)
        except (KeyError, TypeError, IndexError, ValueError):
            out[name] = None
    return out


def trial_measurements(trial, config, rewards, identity=None):
    """Raw metrics as declared by the identity saved with the trial.

    Without a saved identity the declaration is unknown: today's task.toml may declare
    different fields than the version that was graded (see task_identity), so nothing is
    read and the result says so. `config` is kept for callers; it is not consulted."""
    fields = (identity or {}).get('metric_fields')
    if fields is None:
        return {'_unknown': 'no saved scoring identity declares metric_fields'}
    if not isinstance(fields, dict):
        return {'_errors': {'metric_fields': f'not a table: {fields!r}'}}
    path = Path(trial) / 'verifier' / 'details.json'
    try:
        details = json.loads(path.read_text()) if path.is_file() else {}
    except (OSError, ValueError):
        details = {}
    return extract(fields, rewards, details)
