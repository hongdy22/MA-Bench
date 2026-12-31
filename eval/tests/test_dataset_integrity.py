"""Dataset structure, metadata, and SHA-256 manifest integrity tests."""

import hashlib
import json
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_DIR = REPO_ROOT / "dataset"

EXPECTED_TASKS = {
    "E1-gem5-timing",
    "E2-rv64-continuous-application-platform",
    "E3-browser-engine",
    "E4-modelica",
    "E5-sqlite-sustained-storage-query",
    "E6-overleaf",
    "E7-factorio",
    "E8-gtoc12",
    "R1-cvrplib-xl",
    "R2-perfect-1f",
    "R3-lmfdb-mordell-weil-gaps",
    "R4-ordered-induced-matchings",
    "R5-geometric-orthogonal-codes",
    "R6-rcpsp-j120",
    "R7-covering-designs",
    "R8-thomson-sphere",
    "R9-spheres-in-sphere",
    "R10-graded-spheres-in-sphere",
    "R11-graded-circles-in-circle",
    "R12-root-graded-circles-in-square",
}


def test_exact_task_set():
    actual = {p.name for p in DATASET_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")}
    assert actual == EXPECTED_TASKS


def test_each_task_contract_and_cleanliness():
    for name in sorted(EXPECTED_TASKS):
        task_dir = DATASET_DIR / name
        assert (task_dir / "task.toml").is_file(), f"{name}: missing task.toml"
        assert (task_dir / "instruction.md").is_file(), f"{name}: missing instruction.md"
        assert (task_dir / "environment").is_dir(), f"{name}: missing environment/"
        assert (task_dir / "tests").is_dir(), f"{name}: missing tests/"
        assert (task_dir / "solution").is_dir(), f"{name}: missing solution/"

        # Internal authoring/dev directories must never ship in the public dataset.
        assert not (task_dir / ".author").exists(), f"{name}: stray .author directory"
        assert not (task_dir / ".dev").exists(), f"{name}: stray .dev directory"

        # task.toml must parse cleanly and declare standard resource/metadata fields.
        cfg = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
        assert "metadata" in cfg, f"{name}: missing [metadata]"
        assert "agent" in cfg, f"{name}: missing [agent]"
        assert "verifier" in cfg, f"{name}: missing [verifier]"
        assert "environment" in cfg, f"{name}: missing [environment]"

        expected_track = "engineering" if name.startswith("E") else "research"
        track = cfg["metadata"].get("track", "").lower()
        assert track == expected_track, f"{name}: expected track {expected_track!r}, got {track!r}"

        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8").strip()
        assert len(instruction) > 200, f"{name}: instruction.md unexpectedly short"


def test_manifest_matches_dataset_files():
    manifest_path = DATASET_DIR / "MANIFEST.json"
    assert manifest_path.is_file(), "missing dataset/MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["dataset"] == "MA-Bench"
    files = manifest["files"]

    actual_files = {}
    for p in sorted(DATASET_DIR.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(DATASET_DIR).as_posix()
        if rel in ("MANIFEST.json", "README.md"):
            continue
        if "__pycache__" in p.parts or p.name.endswith(".pyc") or p.name == ".DS_Store":
            continue
        actual_files[rel] = p

    assert set(files.keys()) == set(actual_files.keys()), (
        f"MANIFEST mismatch: extra={sorted(set(files) - set(actual_files))[:5]}, "
        f"missing={sorted(set(actual_files) - set(files))[:5]}"
    )
    assert manifest["entries"] == len(actual_files)

    total_bytes = 0
    for rel, p in actual_files.items():
        data = p.read_bytes()
        total_bytes += len(data)
        entry = files[rel]
        assert entry["bytes"] == len(data), f"{rel}: byte size mismatch"
        assert entry["sha256"] == hashlib.sha256(data).hexdigest(), f"{rel}: sha256 mismatch"
    assert manifest["bytes"] == total_bytes
