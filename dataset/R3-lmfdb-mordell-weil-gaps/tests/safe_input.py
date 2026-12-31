"""Bounded submission reader; no filesystem work on import."""
import errno
import json
import os
import stat

MAX_FILE_BYTES = 4_000_000
MAX_JSON_DEPTH = 16
MAX_INTEGER_DIGITS = 620
PATH_INPUT_ERRNOS = frozenset((errno.ENOENT, errno.ENOTDIR, errno.ELOOP,
                               errno.EACCES, errno.EPERM, errno.ENXIO))


class SubmissionError(ValueError):
    pass


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SubmissionError('duplicate JSON key')
        result[key] = value
    return result


def json_integer(token):
    if len(token.lstrip('-')) > MAX_INTEGER_DIGITS:
        raise SubmissionError('JSON integer exceeds digit limit')
    return int(token)


def reject_number(token):
    raise SubmissionError('noninteger JSON number is not allowed')


def check_json_depth(text):
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in '[{':
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise SubmissionError('JSON nesting exceeds depth limit')
        elif char in ']}':
            depth -= 1
            if depth < 0:
                raise SubmissionError('unbalanced JSON delimiters')


def parse_bytes(raw):
    if len(raw) > MAX_FILE_BYTES:
        raise SubmissionError('certificate exceeds file limit')
    try:
        text = raw.decode('utf-8', errors='strict')
        check_json_depth(text)
        return json.loads(text, object_pairs_hook=unique_object,
                          parse_int=json_integer, parse_float=reject_number,
                          parse_constant=reject_number)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise SubmissionError('invalid bounded UTF-8 JSON') from exc


def _open_component(name, flags, parent):
    try:
        return os.open(name, flags, dir_fd=parent)
    except OSError as exc:
        if exc.errno in PATH_INPUT_ERRNOS:
            raise SubmissionError('unavailable or unsafe submission path') from exc
        raise


def read_regular(path):
    name = os.fspath(path)
    if type(name) is not str or '\x00' in name:
        raise SubmissionError('invalid submission path')
    parts = name.split('/')
    if any(part == '..' for part in parts):
        raise SubmissionError('parent path component is not permitted')
    parts = [part for part in parts if part not in ('', '.')]
    if not parts:
        raise SubmissionError('submission filename is required')
    # Root/cwd, read, fstat and close failures are operational, not submissions.
    parent = os.open('/' if name.startswith('/') else '.',
                     os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in parts[:-1]:
            child = _open_component(component, os.O_RDONLY | os.O_DIRECTORY |
                                    os.O_NOFOLLOW | os.O_NONBLOCK, parent)
            try:
                os.close(parent)
            except BaseException:
                os.close(child)
                raise
            parent = child
        fd = _open_component(parts[-1], os.O_RDONLY | os.O_NOFOLLOW |
                             os.O_NONBLOCK, parent)
        try:
            metadata = os.fstat(fd)
            if not stat.S_ISREG(metadata.st_mode):
                raise SubmissionError('certificate must be a regular file')
            if metadata.st_size > MAX_FILE_BYTES:
                raise SubmissionError('certificate exceeds file limit')
            chunks = []
            total = 0
            while total <= MAX_FILE_BYTES:
                chunk = os.read(fd, min(65536, MAX_FILE_BYTES + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            if total > MAX_FILE_BYTES:
                raise SubmissionError('certificate exceeds file limit')
            return b''.join(chunks)
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def load_certificate(path):
    raw = read_regular(path)
    return parse_bytes(raw), raw
