"""Bounded untrusted JSON input and atomic public verifier output."""
import json
import os
from pathlib import Path
import stat
import tempfile


class SubmissionError(ValueError):
    pass


class GraderFault(RuntimeError):
    pass


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise SubmissionError('duplicate JSON key')
        obj[key] = value
    return obj


def _integer(token):
    if len(token.lstrip('-')) > 10:
        raise SubmissionError('integer token exceeds ten digits')
    return int(token)


def _noninteger(token):
    raise SubmissionError('only integer numbers are accepted')


def load_submission(path, limit=131072):
    path = Path(os.path.abspath(path))
    directory = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:-1]:
            next_directory = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                     dir_fd=directory)
            os.close(directory)
            directory = next_directory
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=directory)
        with os.fdopen(descriptor, 'rb') as stream:
            meta = os.fstat(stream.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_size > limit:
                raise SubmissionError('input must be a bounded regular file')
            raw = stream.read(limit + 1)
    except OSError as exc:
        raise SubmissionError('submission is missing or inaccessible') from exc
    finally:
        os.close(directory)
    if len(raw) > limit:
        raise SubmissionError('submission is too large')
    # Bound nesting before the JSON decoder can consume its recursion stack.
    depth = 0
    quoted = escaped = False
    for character in raw:
        if quoted:
            if escaped:
                escaped = False
            elif character == 92:
                escaped = True
            elif character == 34:
                quoted = False
        elif character == 34:
            quoted = True
        elif character in (91, 123):
            depth += 1
            if depth > 8:
                raise SubmissionError('JSON nesting exceeds eight')
        elif character in (93, 125):
            depth -= 1
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                          parse_int=_integer, parse_float=_noninteger,
                          parse_constant=_noninteger)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise SubmissionError('malformed JSON') from exc


def atomic_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            os.fchmod(stream.fileno(), 0o644)
            json.dump(obj, stream, sort_keys=True, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
