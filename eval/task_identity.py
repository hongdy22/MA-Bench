"""Host-side task identities. Never infer a historical score's identity from today's files."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tomllib


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def tree_digest(directory, exclude=(), use_git_index=True):
    """Hash paths, modes and bytes; skipped Git blobs remain part of a sparse task.

    Missing ordinary tracked files are errors, never silently omitted. Working changes
    and untracked, non-ignored files override the index. Symlinks are hashed, not followed.
    """
    directory = Path(directory).resolve()
    if not directory.is_dir():
        raise FileNotFoundError(directory)
    try:
        if not use_git_index:
            raise subprocess.CalledProcessError(1, 'git')
        repo = Path(subprocess.check_output(
            ["git", "-C", str(directory), "rev-parse", "--show-toplevel"], stderr=subprocess.DEVNULL,
            text=True).strip()).resolve()
    except subprocess.CalledProcessError:
        repo = None
    records = {}
    if repo is not None:
        prefix = directory.resolve().relative_to(repo).as_posix()
        def git(*args):
            return subprocess.check_output(["git", "-C", str(repo), *args])
        skipped = {r[2:].decode() for r in git("ls-files", "-t", "-z", "--", prefix).split(b"\0")
                   if r.startswith(b"S ")}
        algorithm = git("rev-parse", "--show-object-format").decode().strip()
        for entry in git("ls-files", "--stage", "-z", "--", prefix).split(b"\0"):
            if not entry:
                continue
            meta, name = entry.decode().split("\t", 1)
            mode, oid, stage = meta.split()
            if stage != "0":
                raise ValueError("unresolved task index conflict: " + name)
            rel = Path(name).relative_to(prefix).as_posix()
            if not os.path.lexists(repo / name):
                if name not in skipped:
                    raise FileNotFoundError(repo / name)
                records[rel] = (mode, oid)
        paths = [repo / p.decode() for p in git(
            "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", prefix).split(b"\0")
                 if p and os.path.lexists(repo / p.decode())]
    else:
        algorithm = "sha1"
        paths = [p for p in directory.rglob("*") if p.is_file() or p.is_symlink()]
    for path in paths:
        rel = path.relative_to(directory).as_posix() if repo is None else path.relative_to(directory.resolve()).as_posix()
        if path.is_symlink():
            data = os.readlink(path).encode()
            h = hashlib.new(algorithm, f"blob {len(data)}\0".encode() + data)
            mode = "120000"
        else:
            h = hashlib.new(algorithm, f"blob {path.stat().st_size}\0".encode())
            with path.open("rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
            mode = "100755" if path.stat().st_mode & 0o111 else "100644"
        records[rel] = (mode, h.hexdigest())
    return digest({k: v for k, v in records.items()
                   if k not in exclude and "__pycache__" not in Path(k).parts})


def task_identity(task, verifier_source_sha256=None):
    """verifier_source_sha256: tree_digest(task / "tests") if the caller already has it."""
    task = Path(task).resolve()
    cfg = tomllib.loads((task / "task.toml").read_text())
    identity = {
        "task_version": cfg.get("task", {}).get("version"),
        "score_version": cfg.get("metadata", {}).get("score_version"),
        "metric_fields": cfg.get("metadata", {}).get("metric_fields", {}),
        "task_config_sha256": hashlib.sha256((task / "task.toml").read_bytes()).hexdigest(),
        "instruction_sha256": hashlib.sha256((task / "instruction.md").read_bytes()).hexdigest(),
        "verifier_source_sha256": verifier_source_sha256 or tree_digest(task / "tests"),
    }
    identity["identity_sha256"] = digest(identity)
    return identity


def read_trial_identity(trial, result):
    """Use only evidence saved with that trial; absent identity remains unknown."""
    path = Path(trial) / "grading-identity.json"
    if not path.is_file():
        path = Path(trial) / "kubernetes" / "verifier-identity.json"
    identity = json.loads(path.read_text()) if path.is_file() else {}
    # Harbor records this at execution time even for historical trials and Docker.
    checksum = result.get("task_checksum")
    if checksum:
        identity = {**identity, "task_checksum": checksum}
    return identity


def identity_key(identity):
    # A regrade identifies today's verifier, but cannot invent the old agent's prompt.
    if not identity or ('agent_task_checksum' in identity and not identity['agent_task_checksum']):
        return None
    return digest(identity) if identity.get('task_checksum') or identity.get('agent_task_checksum') else None
