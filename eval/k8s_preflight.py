"""Render/validate native Kubernetes plans without builds or cluster mutations."""

import argparse
import asyncio
import json
import os
import sys
import tempfile
import tomllib
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent / "environments"))
from harbor.models.task.config import EnvironmentConfig
from harbor.models.trial.paths import TrialPaths
from kubernetes_native import KubernetesEnvironment


async def inspect(args):
    profile = yaml.safe_load(args.config.read_text())
    runtime = profile.get("environment", {})
    if runtime.get("import_path") != "kubernetes_native:KubernetesEnvironment":
        raise ValueError("Select a native Kubernetes job profile")
    paths = (
        [args.path / "task.toml"]
        if (args.path / "task.toml").is_file()
        else sorted(args.path.glob("*/task.toml"))
    )
    if not paths:
        raise ValueError("No task.toml files found")
    scratch = Path(os.environ["MA_BENCH_SCRATCH"]).expanduser().resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix="k8s-preflight-", dir=scratch) as tmp:
        for path in paths:
            data = tomllib.loads(path.read_text())
            phases = [("agent", "environment", data["environment"])]
            verifier = data.get("verifier", {})
            if verifier.get("environment_mode") == "separate":
                phases.append(("verifier", "tests", verifier.get("environment", {})))
            for role, folder, config in phases:
                row = {"task": path.parent.name, "role": role}
                try:
                    env = KubernetesEnvironment(
                        environment_dir=(path.parent / folder).resolve(),
                        environment_name=path.parent.name,
                        session_id="preflight__env"
                        if role == "agent"
                        else "preflight__verifier__grade",
                        trial_paths=TrialPaths(Path(tmp) / "trial"),
                        task_env_config=EnvironmentConfig.model_validate(config),
                        network_policy=EnvironmentConfig.model_validate(
                            config
                        ).resolve_baseline(),
                        cpu_enforcement_policy=runtime.get(
                            "cpu_enforcement_policy", "guarantee"
                        ),
                        memory_enforcement_policy=runtime.get(
                            "memory_enforcement_policy", "guarantee"
                        ),
                        **runtime.get("kwargs", {}),
                    )
                    project = await env._render()
                    env._validate_compose(project)
                    docs = env.manifests()
                    pods = [d for d in docs if d["kind"] == "Pod"]
                    row.update(
                        status="manifest_ready_not_cluster_validated",
                        pod_count=len(pods),
                        resources={
                            d["metadata"]["name"]: d["spec"]["containers"][0][
                                "resources"
                            ]
                            for d in pods
                        },
                    )
                    row["build_required"] = any(
                        s.get("build") for s in project["services"].values()
                    )
                except Exception as exc:  # noqa: BLE001 - report each independent task's failure
                    detail = str(exc).replace(str(scratch), "<scratch>")
                    detail = detail.replace(str(args.path.resolve()), "<tasks>")
                    row.update(
                        status="blocked", error=type(exc).__name__, detail=detail
                    )
                rows.append(row)
    result = {
        "harbor_version": "0.23.0",
        "cluster_tested": False,
        "images_built": False,
        "environment_count": len(rows),
        "manifest_ready": sum(r["status"].startswith("manifest_ready") for r in rows),
        "blocked": sum(r["status"] == "blocked" for r in rows),
        "environments": rows,
    }
    print(
        f"{result['manifest_ready']}/{len(rows)} environment manifests ready; {result['blocked']} blocked. No cluster test or image build."
    )
    for row in rows:
        if row["status"] == "blocked":
            print(f"{row['task']} [{row['role']}]: {row['detail']}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 1 if result["blocked"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-p", "--path", type=Path, default=Path("dataset"))
    parser.add_argument(
        "--config", type=Path, default=Path(__file__).with_name("job.kubernetes.yaml")
    )
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if not os.environ.get("MA_BENCH_SCRATCH"):
        parser.error(
            "Set MA_BENCH_SCRATCH to a writable directory outside the repository"
        )
    return asyncio.run(inspect(args))


if __name__ == "__main__":
    raise SystemExit(main())
