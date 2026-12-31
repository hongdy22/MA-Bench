"""Permissions are established after mounts, before any untrusted child starts."""
import os
from pathlib import Path
import stat


def directory(path, owner, mode, group=None):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    # Ancestors are supervisor-owned. Reject a substituted final symlink and
    # operate on the opened directory, including a bind-mounted directory.
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        group = owner if group is None else group
        actual = os.fstat(fd)
        if (actual.st_uid, actual.st_gid) != (owner, group):
            os.fchown(fd, owner, group)
        os.fchmod(fd, mode)
        actual = os.fstat(fd)
        if (actual.st_uid, actual.st_gid, stat.S_IMODE(actual.st_mode)) != (owner, group, mode):
            raise RuntimeError('runtime directory ownership or mode was not applied')
    finally:
        os.close(fd)


def protect_logs(logs):
    logs = Path(logs)
    logs.mkdir(parents=True, exist_ok=True)
    current = logs.lstat()
    # Harbor reads its host bind mount before container teardown. Preserve a
    # trusted host owner; none of the four native identities may own this dir.
    # A colliding mount owner is changed to the supervisor, failing closed.
    owner, group = current.st_uid, current.st_gid
    if owner in (2000, 2001, 2002, 2003):
        owner, group = os.geteuid(), os.getegid()
    if owner in (2000, 2001, 2002, 2003):
        raise RuntimeError('restricted child cannot own verifier logs')
    directory(logs, owner, 0o700, group)
