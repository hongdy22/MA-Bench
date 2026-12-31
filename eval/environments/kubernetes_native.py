"""Unprivileged, pod-per-service Kubernetes environment for Harbor 0.23.0.

Inspired by harbor-framework/harbor#2819. Unlike its sidecar strategy, each
Compose service has its own Pod/network namespace. No Docker socket, privileged
Pod, hostPath, cloud CLI, or in-cluster image builder is used. See ../README.md.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import tarfile
import tempfile
import time
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_identity import task_identity, tree_digest

from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import (
    EnvironmentCapabilities,
    EnvironmentResourceCapabilities,
)
from harbor.environments.docker import COMPOSE_BUILD_PATH, COMPOSE_PREBUILT_PATH
from harbor.models.trial.config import ResourceMode


class UnsupportedCompose(ValueError):
    """A requested Compose behavior cannot be preserved by this backend."""


# Pre-built pool namespaces (pool mode). "ext" pools admit capabilities, Unconfined
# seccomp/AppArmor (PSA privileged); "std" pools are PSA baseline.
POOL_CLASSES = ("agent-std", "agent-ext", "verifier-std", "verifier-ext")
# Environments sharing one namespace. Single-service environments may share: the
# platform gate denies all ingress, so Pods of different environments cannot talk.
# A namespace holds at most one multi-service environment (its Services use the Compose
# service names, unique per namespace) alongside single-service ones.
DEFAULT_POOL_CAPACITY = {c: 1 for c in POOL_CLASSES}
# Compose semantics Kubernetes cannot express; accepted only when listed explicitly
# in allow_deviations, and then recorded per trial.
DEVIATIONS = ("pids_limit", "tmpfs_options")
# Exec transport. A kubectl exec held open for hours through a remote API server can drop
# (websocket close 1006); harbor then reads /logs/verifier before the test script has written
# its reward. The verifier's test run (recognised by its stdout redirect: harbor passes no
# timeout_sec for it, bounding it from outside) and any command with a timeout of at least
# DETACH_MIN_SEC therefore run detached in the container, polled every DETACH_POLL_SEC.
DETACH_MIN_SEC = 1800
DETACH_POLL_SEC = 30
VERIFIER_STDOUT = "/logs/verifier/test-stdout.txt"
# Attempts for one download stream; a dropped stream is read again from the start.
TRANSFER_ATTEMPTS = 3
# A process in a child user namespace holds a network namespace with only loopback.
LO_HOLDER = (
    "import fcntl,socket,struct,time;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);"
    "f=struct.unpack('16sH',fcntl.ioctl(s,0x8913,struct.pack('16sH',b'lo',0)))[1];"
    "fcntl.ioctl(s,0x8914,struct.pack('16sH',b'lo',f|1));time.sleep(10**9)"
)
LO_HOLDER_PID = "/run/ma-bench-lo-holder.pid"


def _name(value: str) -> str:
    stem = re.sub(r"[^a-z0-9-]", "-", value.lower()).strip("-") or "env"
    return stem[:46].rstrip("-") + "-" + hashlib.sha256(value.encode()).hexdigest()[:12]


def _bytes(value: str | int) -> int:
    match = re.fullmatch(
        r"(\d+(?:\.\d+)?)\s*([kmgt]?)(?:i?b)?", str(value), re.IGNORECASE
    )
    if not match:
        raise ValueError(f"Invalid memory size: {value!r}")
    exponent = {"": 0, "k": 1, "m": 2, "g": 3, "t": 4}[match[2].lower()]
    return math.ceil(float(match[1]) * 1024**exponent)


def _seconds(value: str | float) -> int:
    if isinstance(value, (int, float)):
        return max(1, math.ceil(value))
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|us|ns|h|m|s)", value)
    if not parts or "".join(n + u for n, u in parts) != value:
        raise ValueError(f"Invalid duration: {value!r}")
    scale = {"h": 3600, "m": 60, "s": 1, "ms": 0.001, "us": 0.000001, "ns": 1e-9}
    return max(1, math.ceil(sum(float(n) * scale[u] for n, u in parts)))


class KubernetesEnvironment(BaseEnvironment):
    """Native Kubernetes adapter; kwargs are documented in eval/README.md."""

    @staticmethod
    def type() -> str:
        return "kubernetes"

    @classmethod
    def preflight(cls) -> None:
        if version("harbor") != "0.23.0":
            raise RuntimeError("This adapter is tested against harbor==0.23.0 only")
        for binary in ("kubectl", "docker"):
            if not shutil.which(binary):
                raise RuntimeError(f"{binary} is required (Docker CLI renders Compose)")
        if not os.environ.get("MA_BENCH_SCRATCH"):
            raise RuntimeError(
                "Set MA_BENCH_SCRATCH to a writable directory outside the repository"
            )

    @classmethod
    def resource_capabilities(cls) -> EnvironmentResourceCapabilities:
        return EnvironmentResourceCapabilities(
            cpu_limit=True, cpu_request=True, memory_limit=True, memory_request=True
        )

    @property
    def capabilities(self) -> EnvironmentCapabilities:
        # Hostname allowlisting is the platform proxy's responsibility, not
        # something vanilla NetworkPolicy can promise. Reject Harbor allowlist
        # requests rather than pretending that proxy environment variables suffice.
        return EnvironmentCapabilities(disable_internet=True, docker_compose=True)

    @property
    def _uses_compose(self) -> bool:
        return True

    def _validate_definition(self) -> None:
        if (
            not (self.environment_dir / "Dockerfile").is_file()
            and not (self.environment_dir / "docker-compose.yaml").is_file()
            and not self.task_env_config.docker_image
        ):
            raise FileNotFoundError(
                "Environment needs Dockerfile, docker-compose.yaml, or docker_image"
            )

    def __init__(
        self,
        *args,
        context: str | None = None,
        kubeconfig: str | None = None,
        namespace_prefix: str = "ma-bench",
        image_registry: str | None = None,
        image_builder: str = "docker",
        buildkit_address: str | None = None,
        image_pull_secrets: list[str] | None = None,
        registry_auth_file: str | None = None,
        node_selector: dict[str, str] | None = None,
        tolerations: list[dict] | None = None,
        runtime_class: str | None = None,
        storage_mb: int = 65536,
        sidecar_cpus: int = 1,
        sidecar_memory_mb: int = 1024,
        startup_timeout_sec: int = 600,
        transfer_timeout_sec: int = 600,
        agent_egress_rules: list[dict] | None = None,
        dns_egress_rules: list[dict] | None = None,
        model_egress_on_isolated_agent: bool = False,
        user_namespaces: bool = False,
        pools: dict[str, list[str]] | None = None,
        pool_capacity: dict[str, int] | None = None,
        pool_max_cpus: dict[str, float] | None = None,
        lease_dir: str | None = None,
        lease_timeout_sec: int = 6 * 3600,
        image_manifest: str | None = None,
        allow_deviations: list[str] | None = None,
        snapshot_interval_sec: int | None = None,
        snapshot_max_mb: int = 512,
        **kwargs,
    ):
        if pools is None and os.environ.get("MA_BENCH_K8S_ENV_CONFIG"):
            # `harbor trial regrade` passes no environment kwargs: take them from the
            # pool job config named by this variable (eval/grade_snapshots.py sets it).
            import yaml

            config = yaml.safe_load(
                Path(os.environ["MA_BENCH_K8S_ENV_CONFIG"]).expanduser().read_text()
            )["environment"]["kwargs"]
            kubeconfig, context = kubeconfig or config.get("kubeconfig"), context or config.get("context")
            pools, pool_capacity = config.get("pools"), pool_capacity or config.get("pool_capacity")
            pool_max_cpus = pool_max_cpus or config.get("pool_max_cpus")
            lease_dir = lease_dir or config.get("lease_dir")
            image_manifest = image_manifest or config.get("image_manifest")
            allow_deviations = allow_deviations or config.get("allow_deviations")
            image_builder = config.get("image_builder", image_builder)
            storage_mb = config.get("storage_mb", storage_mb)
            startup_timeout_sec = config.get("startup_timeout_sec", startup_timeout_sec)
            transfer_timeout_sec = config.get("transfer_timeout_sec", transfer_timeout_sec)
        super().__init__(*args, **kwargs)
        for mode in (self._cpu_resource_mode, self._memory_resource_mode):
            if mode not in (ResourceMode.AUTO, ResourceMode.GUARANTEE):
                raise ValueError(
                    "Kubernetes adapter requires auto/guarantee resource policies"
                )
        if image_builder not in ("docker", "buildkit", "none"):
            raise ValueError("image_builder must be docker, buildkit, or none")
        for n in (
            storage_mb,
            sidecar_cpus,
            sidecar_memory_mb,
            startup_timeout_sec,
            transfer_timeout_sec,
        ):
            if not isinstance(n, int) or n <= 0:
                raise ValueError(
                    "Resource sizes and timeouts must be positive integers"
                )
        self.context, self.kubeconfig = context, kubeconfig
        self.image_registry = image_registry.rstrip("/") if image_registry else None
        self.image_builder, self.buildkit_address = image_builder, buildkit_address
        self.image_pull_secrets = image_pull_secrets or []
        self.registry_auth_file = registry_auth_file or os.environ.get(
            "MA_BENCH_REGISTRY_AUTH_FILE"
        )
        if self.registry_auth_file:
            self.image_pull_secrets = [*self.image_pull_secrets, "registry-auth"]
        # Secrets must exist in each generated namespace (e.g. injected by a
        # platform controller). Never read/copy credentials from other namespaces.
        self.node_selector = node_selector or {"kubernetes.io/os": "linux"}
        self.tolerations, self.runtime_class = tolerations or [], runtime_class
        self.storage_mb = max(storage_mb, self.task_env_config.storage_mb or 0)
        self.sidecar_cpus, self.sidecar_memory_mb = sidecar_cpus, sidecar_memory_mb
        self.startup_timeout_sec, self.transfer_timeout_sec = (
            startup_timeout_sec,
            transfer_timeout_sec,
        )
        self.agent_egress_rules = agent_egress_rules or []
        self.dns_egress_rules = (
            dns_egress_rules
            if dns_egress_rules is not None
            else [
                {
                    "to": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {
                                    "kubernetes.io/metadata.name": "kube-system"
                                }
                            },
                            "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
                        }
                    ],
                    "ports": [{"protocol": p, "port": 53} for p in ("UDP", "TCP")],
                }
            ]
        )
        self.model_egress_on_isolated_agent = model_egress_on_isolated_agent
        self.user_namespaces = user_namespaces
        self.owner = uuid4().hex
        self.namespace = _name(f"{namespace_prefix}-{self.session_id}-{self.owner}")
        # Harbor 0.23.0 agent IDs end in __env; separate verifier IDs may be
        # truncated. Unknown IDs are deliberately treated as offline verifiers.
        self.role = "agent" if self.session_id.endswith("__env") else "verifier"
        self._created = False
        self._services: dict[str, dict] = {}
        self._networks: dict[str, dict] = {}
        self._images: dict[str, str] = {}
        # Published by tag only (sidecars from an old manifest without repo_digests); recorded.
        self._unpinned: dict[str, str] = {}
        # Source tree digests taken by this start, reused by its identity record.
        self._tree_digests: dict[Path, str] = {}
        # Pool mode: lease pre-built namespaces instead of creating/deleting them.
        self.pools = pools or {}
        self.pool_mode = bool(self.pools)
        unknown = set(self.pools) - set(POOL_CLASSES)
        if unknown:
            raise ValueError(f"Unknown pool classes: {sorted(unknown)}")
        self.pool_capacity = {**DEFAULT_POOL_CAPACITY, **(pool_capacity or {})}
        # Per-container CPU maximum of a class (the namespaces' LimitRange); unset = no limit.
        self.pool_max_cpus = dict(pool_max_cpus or {})
        if set(self.pool_max_cpus) - set(POOL_CLASSES):
            raise ValueError(f"Unknown pool classes in pool_max_cpus: {sorted(set(self.pool_max_cpus) - set(POOL_CLASSES))}")
        for limit in self.pool_max_cpus.values():
            if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not limit > 0:
                raise ValueError("pool_max_cpus values must be positive numbers")
        self.lease_dir = lease_dir
        self.lease_timeout_sec = lease_timeout_sec
        self.image_manifest = image_manifest
        self.allow_deviations = set(allow_deviations or [])
        if self.allow_deviations - set(DEVIATIONS):
            raise ValueError(f"allow_deviations must be within {sorted(DEVIATIONS)}")
        self.deviations: list[str] = []
        if snapshot_interval_sec is not None and (
            not isinstance(snapshot_interval_sec, int) or snapshot_interval_sec < 60
        ):
            raise ValueError("snapshot_interval_sec must be an integer >= 60")
        self.snapshot_interval_sec = snapshot_interval_sec
        self.snapshot_max_bytes = snapshot_max_mb * 1024**2
        self._snapshot_task: asyncio.Task | None = None
        self._leases: list = []
        self._lo_only = self._fresh_proc = self._lo_active = False
        if self.pool_mode:
            # The platform gate provides DNS and the model proxy in agent pools and
            # admission rejects any rule that leaves the namespace.
            if agent_egress_rules or dns_egress_rules:
                raise ValueError(
                    "Pool mode takes egress from the platform gate; leave agent/dns egress rules unset"
                )
            self.dns_egress_rules, self.agent_egress_rules = [], []

    def _scratch(self):
        root = os.environ.get("MA_BENCH_SCRATCH")
        if not root:
            raise RuntimeError("Set MA_BENCH_SCRATCH outside the repository")
        path = Path(root).expanduser().resolve()
        repo = Path(__file__).resolve().parents[2]
        if path == repo or repo in path.parents:
            raise ValueError("MA_BENCH_SCRATCH must be outside the repository")
        path.mkdir(parents=True, exist_ok=True)
        return tempfile.TemporaryDirectory(prefix="k8s-", dir=path)

    def _kubectl(self, *args: str, namespaced: bool = True) -> list[str]:
        command = ["kubectl"]
        if self.kubeconfig:
            command += ["--kubeconfig", os.path.expanduser(self.kubeconfig)]
        if self.context:
            command += ["--context", self.context]
        if namespaced:
            command += ["--namespace", self.namespace]
        return [*command, *args]

    async def _run(
        self,
        command: list[str],
        *,
        data: bytes | None = None,
        stdin=None,
        stdout=None,
        timeout: float = 60,
        env: dict | None = None,
        check: bool = True,
    ) -> ExecResult:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE if data is not None else stdin,
            stdout=stdout if stdout is not None else asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
        try:
            out, err = await asyncio.wait_for(process.communicate(data), timeout)
        except (asyncio.CancelledError, TimeoutError):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
            raise
        result = ExecResult(
            stdout=(out or b"").decode("utf-8", "replace"),
            stderr=(err or b"").decode("utf-8", "replace"),
            return_code=process.returncode,
        )
        if check and result.return_code:
            # Do not echo argv: commands/env/build arguments may contain secrets.
            raise RuntimeError(
                f"{Path(command[0]).name} failed ({result.return_code}): {result.stderr}"
            )
        return result

    async def _apply(self, documents: list[dict]) -> None:
        await self._run(
            self._kubectl("apply", "-f", "-"),
            data=json.dumps(
                {
                    "apiVersion": "v1",
                    "kind": "List",
                    "items": documents,
                }
            ).encode(),
        )

    async def _apply_pod(self, pod: dict) -> None:
        # Pool namespaces share their ResourceQuota with whatever else runs there, while leases
        # count only our own environments. The API server rejects a pod over the quota at once
        # (Forbidden, nothing created), so wait for room up to startup_timeout_sec.
        deadline = time.monotonic() + self.startup_timeout_sec
        while True:
            try:
                return await self._apply([pod])
            except RuntimeError as exc:
                if "exceeded quota" not in str(exc) or time.monotonic() >= deadline:
                    raise
            await asyncio.sleep(30)

    async def _render(self) -> dict:
        with self._scratch() as tmp:
            base = Path(tmp) / "base.yaml"
            if self.task_env_config.docker_image:
                base.write_text(COMPOSE_PREBUILT_PATH.read_text())
            elif (self.environment_dir / "Dockerfile").is_file():
                base.write_text(COMPOSE_BUILD_PATH.read_text())
            else:
                base.write_text("services:\n  main: {}\n")
            files = [base]
            task = self.environment_dir / "docker-compose.yaml"
            if task.is_file():
                files.append(task)
            files += self.extra_docker_compose_paths
            command = [
                "docker",
                "compose",
                "--project-name",
                "ma-bench",
                "--project-directory",
                str(self.environment_dir),
            ]
            for path in files:
                command += ["-f", str(path)]
            # Avoid Compose's implicit .env lookup and interpolation of arbitrary
            # caller variables. Explicit task/Harbor env only; preserve PATH for CLI.
            empty = Path(tmp) / "empty.env"
            empty.touch()
            command += ["--env-file", str(empty), "config", "--format", "json"]
            env = {
                k: os.environ[k]
                for k in ("PATH", "HOME", "DOCKER_CONFIG")
                if k in os.environ
            }
            env.update(self._startup_env())
            env.update(
                CONTEXT_DIR=str(self.environment_dir.resolve()),
                PREBUILT_IMAGE_NAME=self.task_env_config.docker_image or "",
                MAIN_IMAGE_NAME="ma-bench-main",
                CPUS=str(self._effective_cpus),
                MEMORY=f"{self._effective_memory_mb}M",
                COMPOSE_DISABLE_ENV_FILE="1",
            )
            result = await self._run(command, env=env)
            return json.loads(result.stdout)

    def _validate_compose(self, project: dict) -> None:
        allowed = {"name", "services", "networks"}
        if any(project.get(k) for k in project.keys() - allowed):
            raise UnsupportedCompose(
                "Top-level volumes, configs, secrets, and extensions are not supported"
            )
        self._services = project.get("services", {})
        self._networks = project.get("networks", {})
        if "main" not in self._services:
            raise UnsupportedCompose("Compose must define main")
        for name, net in self._networks.items():
            if (
                net.get("external")
                or net.get("driver", "bridge") != "bridge"
                or net.get("enable_ipv6")
            ):
                raise UnsupportedCompose(
                    f"Network {name}: only private IPv4 bridge semantics are supported"
                )
            unknown = {
                k
                for k in set(net)
                - {"name", "internal", "driver", "driver_opts", "enable_ipv6"}
                if net[k]
            }
            opts = net.get("driver_opts", {})
            if unknown or any(
                k != "com.docker.network.bridge.gateway_mode_ipv4" or v != "isolated"
                for k, v in opts.items()
            ):
                raise UnsupportedCompose(
                    f"Network {name}: unsupported IPAM/driver options"
                )
        known = {
            "image",
            "build",
            "command",
            "entrypoint",
            "environment",
            "working_dir",
            "user",
            "hostname",
            "networks",
            "network_mode",
            "depends_on",
            "healthcheck",
            "cpus",
            "mem_limit",
            "mem_reservation",
            "deploy",
            "read_only",
            "cap_add",
            "cap_drop",
            "security_opt",
            "tmpfs",
            "shm_size",
            "pull_policy",
            "restart",
            "init",
            "pids_limit",
        }
        for name, service in self._services.items():
            if not re.fullmatch(r"[a-z]([a-z0-9-]{0,61}[a-z0-9])?", name):
                raise UnsupportedCompose(
                    f"Service name is not a Kubernetes DNS label: {name}"
                )
            unknown = set(service) - known
            if unknown:
                raise UnsupportedCompose(
                    f"{name}: unsupported Compose fields: {sorted(unknown)}"
                )
            # Kubernetes has no portable per-Pod PID limit or Docker init injection.
            # Pool mode: init -> shareProcessNamespace (pause reaps as PID 1);
            # pids_limit only as an explicitly allowed, recorded deviation.
            if service.get("pids_limit") not in (None, -1, 0):
                if "pids_limit" not in self.allow_deviations:
                    raise UnsupportedCompose(
                        f"{name}: pids_limit needs a platform adaptation or allow_deviations"
                    )
                self.deviations.append(
                    f"{name}: pids_limit {service['pids_limit']} not enforced per Pod"
                )
            if service.get("init") and not self.pool_mode:
                raise UnsupportedCompose(
                    f"{name}: init needs an explicit platform or image adaptation"
                )
            if service.get("restart", "no") not in ("no", ""):
                raise UnsupportedCompose(f"{name}: restart policies are not supported")
            if service.get("network_mode") not in (None, "none"):
                raise UnsupportedCompose(
                    f"{name}: host/shared network modes are not supported"
                )
            for net, options in (service.get("networks") or {}).items():
                if net not in self._networks:
                    raise UnsupportedCompose(f"{name}: unknown network {net}")
                if options and any(v for v in options.values()):
                    raise UnsupportedCompose(
                        f"{name}: network aliases/static addresses are not supported"
                    )
            deploy = service.get("deploy", {})
            if set(deploy) - {"resources"} or set(deploy.get("resources", {})) - {
                "limits",
                "reservations",
            }:
                raise UnsupportedCompose(f"{name}: unsupported deploy policy")
            for value in deploy.get("resources", {}).values():
                if set(value) - {"cpus", "memory"}:
                    raise UnsupportedCompose(f"{name}: unsupported resource type")
            build = service.get("build")
            if build and set(build) - {"context", "dockerfile", "args", "target"}:
                raise UnsupportedCompose(f"{name}: unsupported build options")
            for dependency, spec in service.get("depends_on", {}).items():
                if dependency not in self._services or spec.get("condition") not in (
                    "service_started",
                    "service_healthy",
                ):
                    raise UnsupportedCompose(
                        f"{name}: unsupported dependency {dependency}"
                    )
                if spec.get("restart") or spec.get("required") is False:
                    raise UnsupportedCompose(
                        f"{name}: optional/restarting dependencies are not supported"
                    )
                if spec["condition"] == "service_healthy" and not self._healthcheck(
                    self._services[dependency]
                ):
                    raise UnsupportedCompose(
                        f"{dependency}: explicit healthcheck required; image healthchecks are not imported"
                    )
            self._security(name, service)
            self._volumes(service, record=True)
            self._resources(name, service)
        self._order()  # Cycle detection, before building/pushing or creating a namespace.
        if self.pool_mode:
            main = self._services["main"]
            opts = set(main.get("security_opt") or [])
            # network_mode: none with SYS_ADMIN: the trusted root builds a network
            # namespace with only loopback (literal Docker semantics), see start().
            self._lo_only = (
                main.get("network_mode") == "none"
                and "SYS_ADMIN" in (main.get("cap_add") or [])
            )
            self._fresh_proc = "systempaths=unconfined" in opts
            if self._fresh_proc and "SYS_ADMIN" not in (main.get("cap_add") or []):
                raise UnsupportedCompose(
                    "main: systempaths=unconfined needs SYS_ADMIN to remount /proc"
                )

    def _order(self) -> list[str]:
        result: list[str] = []
        pending = set(self._services)
        while pending:
            ready = sorted(
                n
                for n in pending
                if not (set(self._services[n].get("depends_on", {})) & pending)
            )
            if not ready:
                raise UnsupportedCompose("Cyclic Compose dependencies")
            result.extend(ready)
            pending.difference_update(ready)
        return result

    def _resources(self, name: str, service: dict) -> dict:
        limits = service.get("deploy", {}).get("resources", {}).get("limits", {})
        cpus = service.get("cpus", limits.get("cpus", self.sidecar_cpus))
        memory = service.get(
            "mem_limit", limits.get("memory", self.sidecar_memory_mb * 1024**2)
        )
        if name == "main":
            cpus, memory = self._effective_cpus, self._effective_memory_mb * 1024**2
            for declared in (service.get("cpus"), limits.get("cpus")):
                if declared is not None and float(declared) != float(cpus):
                    raise UnsupportedCompose(
                        "main Compose CPU limit conflicts with Harbor task budget"
                    )
            for declared in (service.get("mem_limit"), limits.get("memory")):
                if declared is not None and _bytes(declared) != memory:
                    raise UnsupportedCompose(
                        "main Compose memory limit conflicts with Harbor task budget"
                    )
        if not math.isfinite(float(cpus)) or float(cpus) <= 0 or _bytes(memory) <= 0:
            raise ValueError("CPU/memory allocations must be positive")
        resources = {
            "cpu": str(cpus),
            "memory": str(_bytes(memory)),
            "ephemeral-storage": f"{self.storage_mb}Mi",
        }
        return {"requests": resources.copy(), "limits": resources.copy()}

    def _security(self, name: str, service: dict) -> dict:
        security: dict[str, Any] = {
            "privileged": False,
            "readOnlyRootFilesystem": bool(service.get("read_only")),
        }
        caps = {
            k: service[field]
            for k, field in (("add", "cap_add"), ("drop", "cap_drop"))
            if service.get(field)
        }
        if caps:
            security["capabilities"] = caps
        # Root main is necessary for Harbor install/copy; agent.exec switches to
        # the task's user using su. Sidecars retain their image USER unless set.
        if name == "main":
            security["runAsUser"] = 0
        user = service.get("user")
        if user is not None:
            match = re.fullmatch(r"(\d+)(?::(\d+))?", str(user))
            if not match or name == "main" and int(match[1]) != 0:
                raise UnsupportedCompose(
                    f"{name}: named users/non-root main need image-specific adaptation"
                )
            security["runAsUser"] = int(match[1])
            if match[2]:
                security["runAsGroup"] = int(match[2])
        for opt in service.get("security_opt", []):
            key, _, value = opt.replace(":", "=", 1).partition("=")
            if key == "no-new-privileges" and value in ("", "true"):
                security["allowPrivilegeEscalation"] = False
            elif key == "seccomp" and value == "unconfined":
                security["seccompProfile"] = {"type": "Unconfined"}
            elif (
                key == "systempaths" and value == "unconfined" and self.user_namespaces
            ):
                security["procMount"] = "Unmasked"
            elif key == "systempaths" and value == "unconfined" and self.pool_mode:
                # No user namespaces needed: start() remounts a fresh /proc as the
                # trusted root (initial user namespace), which needs mount(2).
                security["appArmorProfile"] = {"type": "Unconfined"}
            else:
                raise UnsupportedCompose(f"{name}: unsupported security option {opt!r}")
        return security

    def _volumes(
        self, service: dict, record: bool = False
    ) -> tuple[list[dict], list[dict]]:
        volumes, mounts = [], []
        entries = list(service.get("tmpfs", []))
        if service.get("shm_size"):
            entries.append(f"/dev/shm:size={service['shm_size']}")
        for i, entry in enumerate(entries):
            path, _, options = entry.partition(":")
            size = None
            # K8s emptyDir cannot promise Docker tmpfs mount flags or mode.
            for option in filter(None, options.split(",")):
                if option.startswith("size="):
                    size = str(_bytes(option[5:]))
                elif option != "rw":
                    if "tmpfs_options" not in self.allow_deviations:
                        raise UnsupportedCompose(
                            f"tmpfs option {option!r} requires an explicit adaptation"
                        )
                    if record:
                        self.deviations.append(
                            f"tmpfs {path}: option {option} not applied (emptyDir)"
                        )
            if not path.startswith("/"):
                raise UnsupportedCompose("tmpfs target must be absolute")
            empty = {"medium": "Memory"}
            if size:
                empty["sizeLimit"] = size
            volumes.append({"name": f"tmpfs-{i}", "emptyDir": empty})
            mounts.append({"name": f"tmpfs-{i}", "mountPath": path})
        return volumes, mounts

    @staticmethod
    def _healthcheck(service: dict) -> dict | None:
        health = service.get("healthcheck") or {}
        test = health.get("test", [])
        if health.get("disable") or not test or test[0] == "NONE":
            return None
        if set(health) - {
            "test",
            "disable",
            "interval",
            "timeout",
            "retries",
            "start_period",
        }:
            raise UnsupportedCompose("Unsupported healthcheck timing option")
        if test[0] == "CMD":
            command = test[1:]
        elif test[0] == "CMD-SHELL" and len(test) == 2:
            command = ["/bin/sh", "-c", test[1]]
        else:
            raise UnsupportedCompose("Unsupported healthcheck command")
        return {
            "exec": {"command": command},
            "periodSeconds": _seconds(health.get("interval", "30s")),
            "timeoutSeconds": _seconds(health.get("timeout", "30s")),
            "failureThreshold": int(health.get("retries", 3)),
            "initialDelaySeconds": _seconds(health["start_period"])
            if health.get("start_period")
            else 0,
        }

    def _object(self, name: str) -> str:
        """Pod/NetworkPolicy name; unique per environment in shared pool namespaces."""
        return f"{name}-{self.owner[:10]}" if self.pool_mode else name

    def _selector(self, name: str) -> dict:
        labels = {"ma-bench/service": name}
        if self.pool_mode:
            labels["ma-bench/owner"] = self.owner
        return labels

    def _meta(self, name: str, object_name: str | None = None) -> dict:
        return {
            "name": object_name or self._object(name),
            "namespace": self.namespace,
            "labels": {
                "ma-bench/owner": self.owner,
                "ma-bench/service": name,
                "ma-bench/role": self.role,
            },
        }

    def _network_names(self, service: dict) -> set[str]:
        if service.get("network_mode") == "none":
            return set()
        return set(service.get("networks") or {"default": {}})

    def _offline(self, name: str, service: dict) -> bool:
        return (
            name == "main"
            and (self.role == "verifier" or self._network_disabled)
            or service.get("network_mode") == "none"
        )

    def manifests(self) -> list[dict]:
        """Build inspectable resources; no cluster calls or secret values needed."""
        documents = [
            {
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": self._meta("default-deny"),
                "spec": {
                    "podSelector": (
                        {"matchLabels": {"ma-bench/owner": self.owner}}
                        if self.pool_mode
                        else {}
                    ),
                    "policyTypes": ["Ingress", "Egress"],
                    "ingress": [],
                    "egress": [],
                },
            }
        ]
        for name, service in self._services.items():
            peers = [
                other
                for other, spec in self._services.items()
                if not self._offline(other, spec)
                and self._network_names(service) & self._network_names(spec)
            ]
            ingress, egress = [], []
            if not self._offline(name, service):
                selectors = [
                    {"podSelector": {"matchLabels": self._selector(p)}}
                    for p in sorted(peers)
                ]
                if selectors:
                    ingress.append({"from": selectors})
                    egress.append({"to": selectors})
                egress.extend(self.dns_egress_rules)
            if (
                name == "main"
                and self.role == "agent"
                and not self._network_disabled
                and (
                    not self._offline(name, service)
                    or self.model_egress_on_isolated_agent
                )
            ):
                egress.extend(self.agent_egress_rules)
            documents.append(
                {
                    "apiVersion": "networking.k8s.io/v1",
                    "kind": "NetworkPolicy",
                    "metadata": self._meta(name),
                    "spec": {
                        "podSelector": {"matchLabels": self._selector(name)},
                        "policyTypes": ["Ingress", "Egress"],
                        "ingress": ingress,
                        "egress": egress,
                    },
                }
            )
            # Headless Services expose all ports without guessing Docker EXPOSE.
            # Pool mode: only multi-service environments (they hold the namespace).
            if not self.pool_mode or len(self._services) > 1:
                documents.append(
                    {
                        "apiVersion": "v1",
                        "kind": "Service",
                        "metadata": self._meta(name, object_name=name),
                        "spec": {
                            "clusterIP": "None",
                            "publishNotReadyAddresses": True,
                            "selector": self._selector(name),
                        },
                    }
                )
            volumes, mounts = self._volumes(service)
            environment = dict(service.get("environment") or {})
            if name == "main":
                environment.update(self._startup_env())
            container = {
                "name": "task",
                "image": self._images.get(name, service.get("image", "UNBUILT")),
                "imagePullPolicy": "Always",
                "resources": self._resources(name, service),
                "securityContext": self._security(name, service),
                "volumeMounts": mounts,
                "env": [
                    {"name": k, "value": str(v)}
                    for k, v in environment.items()
                    if v is not None
                ],
            }
            for src, dst in (("entrypoint", "command"), ("command", "args")):
                if service.get(src) is not None:
                    value = service[src]
                    if not value:
                        raise UnsupportedCompose(
                            f"{name}: empty {src} cannot clear image defaults through Kubernetes"
                        )
                    container[dst] = (
                        shlex.split(value) if isinstance(value, str) else value
                    )
            workdir = self.task_env_config.workdir if name == "main" else None
            if workdir or service.get("working_dir"):
                container["workingDir"] = workdir or service["working_dir"]
            if probe := self._healthcheck(service):
                container["readinessProbe"] = probe
            spec = {
                "containers": [container],
                "volumes": volumes,
                "restartPolicy": "Never",
                "automountServiceAccountToken": False,
                "enableServiceLinks": False,
                "nodeSelector": self.node_selector,
                "tolerations": self.tolerations,
                "terminationGracePeriodSeconds": 10,
                "imagePullSecrets": [{"name": s} for s in self.image_pull_secrets],
            }
            if service.get("hostname"):
                spec["hostname"] = service["hostname"]
            if service.get("init"):
                spec["shareProcessNamespace"] = True
            if self.runtime_class:
                spec["runtimeClassName"] = self.runtime_class
            if self.user_namespaces:
                spec["hostUsers"] = False
            documents.append(
                {
                    "apiVersion": "v1",
                    "kind": "Pod",
                    "metadata": self._meta(name),
                    "spec": spec,
                }
            )
        return documents

    def _published_images(self) -> None:
        """Map every service to its already published image (by digest).

        A formal verifier's own images (main, and any service built from the tests
        context) must resolve to an immutable digest. A source_image sidecar (an
        unmodified upstream image copied to the registry) uses its digest when the
        manifest row has one; a row without repo_digests runs by tag, and the tag is
        recorded under `unpinned_images` in the verifier identity rather than failing."""
        rows = json.loads(Path(self.image_manifest).expanduser().read_text())
        task, role = self.environment_dir.parent.name, self.environment_dir.name
        context_digest = None  # hashed at most once per call, not once per service
        self._unpinned = {}
        for name in self._services:
            row = next(
                (
                    r
                    for r in rows
                    if r.get("task") == task
                    and r.get("role") == role
                    and r.get("service") == name
                    and r.get("status") == "pushed"
                ),
                None,
            )
            if row is None:
                raise RuntimeError(f"{task}/{role}/{name}: image not published")
            if (role == 'tests' and (name == 'main' or 'source_image' not in row)
                    and (self.environment_dir.parent / 'task.toml').is_file()):
                if context_digest is None:
                    context_digest = tree_digest(self.environment_dir)
                    self._tree_digests[self.environment_dir.resolve()] = context_digest
                if row.get('context_sha256') != context_digest:
                    raise RuntimeError(f'{task}/{role}/{name}: verifier image source is unbound or stale; rebuild and update the image manifest')
            repository = row["image"].rsplit(":", 1)[0]
            self._images[name] = next(
                (d for d in row.get("repo_digests", []) if d.startswith(repository + "@")),
                row["image"],
            )
            if role == 'tests' and (self.environment_dir.parent / 'task.toml').is_file():
                if not re.search(r'@sha256:[0-9a-f]{64}$', self._images[name]):
                    if name == 'main' or 'source_image' not in row:
                        raise RuntimeError(f'{task}/{role}/{name}: formal verifier needs an immutable image digest')
                    self._unpinned[name] = self._images[name]
                    self.logger.warning("%s/%s/%s: sidecar has no published digest; using tag %s",
                                        task, role, name, self._images[name])

    async def _build_images(self, force_build: bool) -> None:
        if self.image_manifest:
            if force_build:
                raise ValueError("image_manifest selects published images; no rebuild")
            self._published_images()
            return
        for name, service in self._services.items():
            build = service.get("build")
            if name == "main" and self.task_env_config.docker_image and not force_build:
                self._images[name] = self.task_env_config.docker_image
                continue
            if not build:
                if not service.get("image"):
                    raise UnsupportedCompose(f"{name}: missing image/build")
                self._images[name] = service["image"]
                continue
            if self.image_builder == "none" or not self.image_registry:
                raise ValueError(
                    "Dockerfile tasks require image_builder and image_registry"
                )
            context = Path(build.get("context", self.environment_dir)).resolve()
            if not context.is_dir():
                raise UnsupportedCompose(
                    "Only local directory build contexts are supported"
                )
            dockerfile = (context / build.get("dockerfile", "Dockerfile")).resolve()
            if not dockerfile.is_file() or not dockerfile.is_relative_to(context):
                raise UnsupportedCompose(
                    "Dockerfile must exist inside its build context"
                )
            tag = f"{self.image_registry}/{_name(self.environment_name + '-' + name)}:{self.owner}"
            args = build.get("args") or {}
            if any(v is None for v in args.values()):
                raise UnsupportedCompose("Build arguments must have explicit values")
            if self.image_builder == "docker":
                command = [
                    "docker",
                    "buildx",
                    "build",
                    "--push",
                    "--tag",
                    tag,
                    "--file",
                    str(dockerfile),
                ]
                if force_build:
                    command.append("--no-cache")
                if build.get("target"):
                    command += ["--target", build["target"]]
                for k, v in args.items():
                    command += ["--build-arg", f"{k}={v}"]
                command.append(str(context))
            else:
                command = ["buildctl"]
                if self.buildkit_address:
                    command += ["--addr", self.buildkit_address]
                command += [
                    "build",
                    "--frontend",
                    "dockerfile.v0",
                    "--local",
                    f"context={context}",
                    "--local",
                    f"dockerfile={dockerfile.parent}",
                    "--opt",
                    f"filename={dockerfile.name}",
                    "--output",
                    f"type=image,name={tag},push=true",
                ]
                if force_build:
                    command.append("--no-cache")
                if build.get("target"):
                    command += ["--opt", f"target={build['target']}"]
                for k, v in args.items():
                    command += ["--opt", f"build-arg:{k}={v}"]
            await self._run(command, timeout=self.task_env_config.build_timeout_sec)
            self._images[name] = tag

    async def _wait_service(self, name: str, healthy: bool = True) -> None:
        deadline = time.monotonic() + self.startup_timeout_sec
        detail = "not scheduled"
        while time.monotonic() < deadline:
            result = await self._run(
                self._kubectl("get", "pod", self._object(name), "-o", "json")
            )
            status = json.loads(result.stdout).get("status", {})
            detail = (
                status.get("message")
                or status.get("reason")
                or str(status.get("conditions", []))
            )
            if status.get("phase") in ("Failed", "Succeeded"):
                raise RuntimeError(f"Pod {name} terminated before startup: {detail}")
            for container in status.get("containerStatuses", []):
                state = container.get("state", {})
                if "terminated" in state:
                    raise RuntimeError(
                        f"Pod {name} container terminated: {state['terminated']}"
                    )
                waiting = state.get("waiting", {})
                if waiting.get("reason") in (
                    "ErrImagePull",
                    "ImagePullBackOff",
                    "CreateContainerConfigError",
                ):
                    raise RuntimeError(f"Pod {name}: {waiting}")
            if status.get("phase") == "Running" and (
                not healthy
                or any(
                    c.get("type") == "Ready" and c.get("status") == "True"
                    for c in status.get("conditions", [])
                )
            ):
                return
            await asyncio.sleep(1)
        raise TimeoutError(f"Pod {name} not ready: {detail}")

    async def start(self, force_build: bool = False) -> None:
        self._tree_digests = {}
        project = await self._render()
        self._validate_compose(project)
        self.manifests()  # Complete semantic preflight before building/pushing.
        if self.pool_mode and not self.pools.get(pool := self._pool_class()):
            # Fail before building if no configured class can hold this environment.
            raise RuntimeError(f"No {pool} namespaces configured")
        await self._build_images(force_build)
        if (self.environment_dir.parent / "task.toml").is_file():
            # The verifier's tests tree was hashed for the image check; the identity
            # records that same digest instead of hashing the tree again.
            tests = (self.environment_dir.parent / "tests").resolve()
            identity = task_identity(
                self.environment_dir.parent,
                verifier_source_sha256=self._tree_digests.get(tests),
            )
            identity['images'] = dict(sorted(self._images.items()))
            if self._unpinned:
                identity['unpinned_images'] = dict(sorted(self._unpinned.items()))
            path = self.trial_paths.trial_dir / 'kubernetes' / f'{self.role}-identity.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(identity, sort_keys=True, indent=2) + '\n')
        ns = {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": self.namespace,
                "labels": {
                    "ma-bench/owner": self.owner,
                    "app.kubernetes.io/name": "ma-bench",
                },
            },
        }
        try:
            if self.pool_mode:
                await self._lease()
            else:
                # create, not apply: never adopt/overwrite an existing namespace.
                self._created = True
                await self._run(
                    self._kubectl("create", "-f", "-", namespaced=False),
                    data=json.dumps(ns).encode(),
                )
            if self.registry_auth_file:
                auth = Path(self.registry_auth_file).expanduser().read_text()
                if not isinstance(json.loads(auth).get("auths"), dict):
                    raise ValueError(
                        "registry_auth_file must contain Docker auths (credential helpers are not usable by kubelet)"
                    )
                await self._apply(
                    [
                        {
                            "apiVersion": "v1",
                            "kind": "Secret",
                            "metadata": self._meta("registry-auth"),
                            "type": "kubernetes.io/dockerconfigjson",
                            "stringData": {".dockerconfigjson": auth},
                        }
                    ]
                )
            documents = self.manifests()
            await self._apply([d for d in documents if d["kind"] != "Pod"])
            pods = {
                d["metadata"]["labels"]["ma-bench/service"]: d
                for d in documents
                if d["kind"] == "Pod"
            }
            for name in self._order():
                for dependency, spec in (
                    self._services[name].get("depends_on", {}).items()
                ):
                    await self._wait_service(
                        dependency, spec["condition"] == "service_healthy"
                    )
                await self._apply_pod(pods[name])
            for name in self._order():
                await self._wait_service(name)
            result = await self.ensure_dirs(self._mount_targets(writable_only=True))
            if result is not None and result.return_code:
                raise RuntimeError("Unable to prepare Harbor log directories")
            await self._upload_environment_dir_after_start()
            if self.pool_mode:
                await self._prepare_main()
            if self.snapshot_interval_sec and self.role == "agent":
                self._snapshot_task = asyncio.create_task(self._artifact_snapshots())
        except BaseException:
            # Includes cancellation by Harbor's environment-start timeout.
            try:
                await asyncio.shield(self.stop(delete=True))
            except Exception as cleanup_error:  # noqa: BLE001 - preserve original failure, report cleanup failure
                self.logger.error(
                    "Namespace cleanup needs attention: %s", cleanup_error
                )
            raise

    def _pool_class(self) -> str:
        """The role's std class, or ext if a service needs capabilities or Unconfined
        profiles, or if a container needs more CPUs than pool_max_cpus allows in std
        (the namespaces' LimitRange). Raises if no class can hold the environment."""
        extended = any(
            service.get("cap_add")
            or set(service.get("security_opt") or []) - {"no-new-privileges:true"}
            for service in self._services.values()
        )
        cpus = max(
            (float(self._resources(name, service)["limits"]["cpu"])
             for name, service in self._services.items()),
            default=0.0,
        )
        for level in (["ext"] if extended else ["std", "ext"]):
            pool = f"{self.role}-{level}"
            limit = self.pool_max_cpus.get(pool)
            if limit is None or cpus <= limit:
                return pool
        limits = {k: v for k, v in self.pool_max_cpus.items() if k.startswith(self.role)}
        raise RuntimeError(
            f"A {cpus:g}-CPU container exceeds pool_max_cpus of every {self.role} class {limits}"
        )

    async def _lease(self) -> None:
        """Take one slot of a pool namespace, packing namespaces one by one.

        A multi-service environment also takes the namespace's "services" lock: its
        headless Services use the Compose service names, which must be unique within
        a namespace, so at most one multi-service environment shares a namespace with
        single-service ones (which create no Services). Size pool_capacity so that one
        multi-service environment plus the other slots fit the namespace quota.

        Leases are advisory file locks under lease_dir, i.e. coordinated per runner
        host. Several runners sharing the same pools need a shared lease_dir."""
        pool = self._pool_class()
        namespaces = self.pools.get(pool) or []
        if not namespaces:
            raise RuntimeError(f"No {pool} namespaces configured")
        capacity = self.pool_capacity[pool]
        directory = Path(self.lease_dir or Path(os.environ["MA_BENCH_SCRATCH"]) / "k8s-leases")
        directory.mkdir(parents=True, exist_ok=True)
        multi = len(self._services) > 1
        deadline = time.monotonic() + self.lease_timeout_sec
        while time.monotonic() < deadline:
            for namespace in namespaces:
                for slot in range(capacity):
                    names = [f"{namespace}.{slot}"] + ([f"{namespace}.services"] if multi else [])
                    held = []
                    for name in names:
                        handle = (directory / name).open("a")
                        try:
                            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            handle.close()
                            break
                        held.append(handle)
                    if len(held) == len(names):
                        self.namespace, self._leases, self._created = namespace, held, True
                        return
                    for handle in held:
                        handle.close()
            await asyncio.sleep(2)
        raise TimeoutError(f"No free {pool} namespace within {self.lease_timeout_sec}s")

    def _release(self) -> None:
        for handle in self._leases:
            handle.close()
        self._leases = []

    async def _prepare_main(self) -> None:
        """Pool mode: Docker semantics that need the trusted root after start."""
        steps = []
        if self._fresh_proc:
            # systempaths=unconfined: an unmasked /proc in this container's mount ns.
            steps.append("mount -t proc proc /proc")
        if self._lo_only:
            # network_mode: none, literally: a network namespace with only loopback,
            # entered by every later exec (see service_exec).
            steps.append(
                f"(setsid unshare -U -r -n python3 -c {shlex.quote(LO_HOLDER)} "
                f"</dev/null >/dev/null 2>&1 & echo $! > {LO_HOLDER_PID})"
                f" && sleep 1 && test -e /proc/$(cat {LO_HOLDER_PID})/ns/net"
            )
        if not steps:
            return
        result = await self.service_exec(" && ".join(steps), user="root", timeout_sec=60)
        if result.return_code:
            raise RuntimeError(f"Could not prepare main: {result.stderr[-400:]}")
        self._lo_active = self._lo_only

    async def _artifact_snapshots(self) -> None:
        """Copy the task's artifacts every snapshot_interval_sec into snapshots/<UTC time>/.

        Uses Harbor's own ArtifactHandler, so each snapshot has the layout and
        manifest.json of the final artifacts/ directory and can be re-graded later
        (eval/grade_snapshots.py). A snapshot is taken while the agent works; a file
        being written at that moment may be caught half-written. Files unchanged since
        the previous snapshot become hard links to it; a snapshot larger than
        snapshot_max_mb is dropped and recorded as skipped."""
        import filecmp
        from datetime import datetime, timezone

        from harbor.models.task.config import TaskConfig
        from harbor.models.trial.paths import EnvironmentPaths
        from harbor.trial.artifact_handler import ArtifactHandler

        config = TaskConfig.model_validate_toml(
            (self.environment_dir.parent / "task.toml").read_text()
        )
        if not config.artifacts:
            return
        handler = ArtifactHandler(artifacts=config.artifacts, logger=self.logger)
        source = EnvironmentPaths.for_os(config.environment.os).artifacts_dir
        root = self.trial_paths.trial_dir / "snapshots"
        previous: Path | None = None
        count = 0
        while True:
            await asyncio.sleep(self.snapshot_interval_sec)
            taken = datetime.now(timezone.utc)
            count += 1
            target = root / f"{taken:%Y%m%dT%H%M%SZ}-{count:03d}"
            try:
                handler.begin_collection()
                await handler.download_artifacts(self, target, source_artifacts_dir=source)
                files = [f for f in target.rglob("*") if f.is_file() and not f.is_symlink()]
                size = sum(f.stat().st_size for f in files)
                record = {"taken_at": taken.isoformat(), "bytes": size}
                if size > self.snapshot_max_bytes:
                    shutil.rmtree(target)
                    target.mkdir(parents=True)
                    record["skipped"] = f"larger than {self.snapshot_max_bytes} bytes"
                elif previous is not None:
                    for file in files:
                        old = previous / file.relative_to(target)
                        if old.is_file() and filecmp.cmp(old, file, shallow=False):
                            file.unlink()
                            os.link(old, file)
                    previous = target
                else:
                    previous = target
                (target / "snapshot.json").write_text(json.dumps(record) + "\n")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - a missed snapshot must not end the trial
                self.logger.warning("Artifact snapshot failed: %s", exc)

    async def _snapshot(self) -> None:
        selector = ["-l", f"ma-bench/owner={self.owner}"] if self.pool_mode else []
        result = await self._run(
            self._kubectl("get", "pods", *selector, "-o", "json"), check=False
        )
        if result.return_code:
            return
        # Persist status/resources only, never full Pod specs (contain env secrets).
        items = json.loads(result.stdout).get("items", [])
        report = {
            "namespace": self.namespace,
            "role": self.role,
            "pods": [
                {
                    "name": p["metadata"]["name"],
                    "status": p.get("status", {}),
                    "resources": [
                        c.get("resources", {}) for c in p["spec"]["containers"]
                    ],
                    "images": [c.get("image") for c in p["spec"]["containers"]],
                }
                for p in items
            ],
        }
        if self.pool_mode:
            report["deviations"] = self.deviations
        name = f"{self.namespace}-{self.owner[:10]}" if self.pool_mode else self.namespace
        path = self.trial_paths.trial_dir / "kubernetes" / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + "\n")

    async def stop(self, delete: bool = True) -> None:
        if self._snapshot_task is not None:
            self._snapshot_task.cancel()
            try:
                await self._snapshot_task
            except asyncio.CancelledError:
                pass
            self._snapshot_task = None
        if not self._created:
            return
        try:
            await self._snapshot()
        except Exception as exc:  # noqa: BLE001 - diagnostics must not prevent resource cleanup
            self.logger.warning("Could not collect Kubernetes status: %s", exc)
        if not delete:
            return  # Retain Pods for explicit debugging; no silent destructive stop.
        if self.pool_mode:
            # Pool namespaces belong to the platform: delete only this environment's
            # objects (selected by its own owner label), then release the lease.
            await self._run(
                self._kubectl(
                    "delete",
                    "pod,service,networkpolicy",
                    "-l",
                    f"ma-bench/owner={self.owner}",
                    "--ignore-not-found",
                    "--wait=true",
                    "--timeout=120s",
                ),
                timeout=130,
            )
            self._created = False
            self._release()
            return
        # The per-instance ownership label is checked again before deletion.
        result = await self._run(
            self._kubectl(
                "get",
                "namespace",
                self.namespace,
                "--ignore-not-found",
                "-o",
                "json",
                namespaced=False,
            )
        )
        if not result.stdout.strip():
            self._created = False
            return
        namespace = json.loads(result.stdout)
        if namespace["metadata"].get("labels", {}).get("ma-bench/owner") != self.owner:
            raise RuntimeError("Refusing to delete a namespace owned by another run")
        await self._run(
            self._kubectl(
                "delete",
                "namespace",
                self.namespace,
                "--wait=true",
                "--timeout=120s",
                namespaced=False,
            ),
            timeout=130,
        )
        self._created = False

    async def service_exec(
        self,
        command: str,
        *,
        service: str | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: int | None = None,
        user: str | int | None = None,
    ) -> ExecResult:
        service = service or "main"
        if service not in self._services:
            raise ValueError(f"Unknown service: {service}")
        if service == "main":
            user, env = self._resolve_user(user), self._merge_env(env)
            cwd = cwd or self.task_env_config.workdir
        shell = "/bin/bash" if service == "main" else "/bin/sh"
        if cwd:
            command = f"cd {shlex.quote(cwd)} && {command}"
        argv = [shell, "-lc" if service == "main" else "-c", command]
        if env:
            if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) for k in env):
                raise ValueError("Invalid environment variable name")
            argv = ["env", *[f"{k}={v}" for k, v in env.items()], *argv]
        if user is not None and str(user) not in ("root", "0"):
            if service != "main":
                raise UnsupportedCompose("Sidecar exec user override is not supported")
            identity = shlex.quote(str(user))
            if str(user).isdigit():
                identity = f'"$(getent passwd {identity} | cut -d: -f1)"'
            argv = [
                "sh",
                "-c",
                f"exec su -s /bin/sh {identity} -c {shlex.quote(shlex.join(argv))}",
            ]
        # Local kubectl timeouts alone do not stop remote work. GNU timeout in
        # main bounds the remote command and its process group as well.
        if timeout_sec:
            argv = ["timeout", "-k", "10", str(timeout_sec), *argv]
        if service == "main" and self._lo_active:
            argv = [
                "sh",
                "-c",
                f'exec nsenter --net=/proc/"$(cat {LO_HOLDER_PID})"/ns/net "$@"',
                "sh",
                *argv,
            ]
        # The verifier's test run has no timeout_sec (harbor bounds it with asyncio.wait_for);
        # it is recognised by its stdout redirect into /logs/verifier/test-stdout.txt.
        if (timeout_sec and timeout_sec >= DETACH_MIN_SEC) or (
            self.role == "verifier" and service == "main" and VERIFIER_STDOUT in command
        ):
            return await self._exec_detached(service, argv, timeout_sec or 172800)
        return await self._run(
            self._kubectl("exec", self._object(service), "-c", "task", "--", *argv),
            timeout=timeout_sec + 30 if timeout_sec else 172800,
            check=False,
        )

    async def _exec_detached(
        self, service: str, argv: list[str], timeout_sec: int
    ) -> ExecResult:
        """Run argv detached in the container and poll for its exit status with short execs.

        The command, its user, environment, GNU timeout and network namespace are those of
        the attached path; only the transport differs. Output goes to files next to the exit
        status and is read back once the command has finished. A dropped probe is retried."""
        base = f"/tmp/.ma-bench-exec-{uuid4().hex[:12]}"
        body = (
            f"{shlex.join(argv)} >{base}.out 2>{base}.err; "
            f"echo $? >{base}.rc.tmp; mv {base}.rc.tmp {base}.rc"
        )
        launch = f"setsid sh -c {shlex.quote(body)} </dev/null >/dev/null 2>&1 & echo started"

        def kubectl(*command: str) -> list[str]:
            return self._kubectl("exec", self._object(service), "-c", "task", "--", *command)

        started = await self._run(kubectl("sh", "-c", launch), timeout=120, check=False)
        if started.return_code or "started" not in started.stdout:
            return started
        deadline = time.monotonic() + timeout_sec + 120
        while time.monotonic() < deadline:
            await asyncio.sleep(DETACH_POLL_SEC)
            probe = await self._run(
                kubectl("sh", "-c", f"cat {base}.rc 2>/dev/null || true"), timeout=120, check=False
            )
            code = probe.stdout.strip()
            if probe.return_code or not code.lstrip("-").isdigit():
                continue  # still running, or the probe itself dropped
            out = await self._run(kubectl("cat", f"{base}.out"), timeout=600, check=False)
            err = await self._run(kubectl("cat", f"{base}.err"), timeout=600, check=False)
            await self._run(
                kubectl("rm", "-f", f"{base}.out", f"{base}.err", f"{base}.rc"),
                timeout=60,
                check=False,
            )
            return ExecResult(stdout=out.stdout, stderr=err.stdout, return_code=int(code))
        return ExecResult(
            stdout="",
            stderr=f"detached command did not finish within {timeout_sec}s",
            return_code=124,
        )

    async def exec(
        self, command, cwd=None, env=None, timeout_sec=None, user=None
    ) -> ExecResult:
        return await self.service_exec(
            command, cwd=cwd, env=env, timeout_sec=timeout_sec, user=user
        )

    async def stop_service(self, service: str) -> None:
        if service not in self._services:
            raise ValueError(f"Unknown service: {service}")
        await self._run(
            self._kubectl(
                "delete",
                "pod",
                self._object(service),
                "--ignore-not-found",
                "--wait=true",
                "--timeout=60s",
            ),
            timeout=70,
        )

    async def _upload(self, source: Path, target: str, directory: bool) -> None:
        if not target.startswith("/"):
            raise ValueError("Transfer destination must be absolute")
        dest = target if directory else str(Path(target).parent)
        with self._scratch() as tmp:
            archive = Path(tmp) / "transfer.tar"
            with tarfile.open(archive, "w") as tar:
                if directory:
                    for child in source.iterdir():
                        tar.add(child, arcname=child.name)
                else:
                    tar.add(source, arcname=Path(target).name)
            with archive.open("rb") as stream:
                await self._run(
                    self._kubectl(
                        "exec",
                        "-i",
                        self._object("main"),
                        "-c",
                        "task",
                        "--",
                        "sh",
                        "-c",
                        # Never restore runner-side owners: main may lack CAP_CHOWN.
                        f"mkdir -p {shlex.quote(dest)} && tar xf - --no-same-owner -C {shlex.quote(dest)}",
                    ),
                    stdin=stream,
                    timeout=self.transfer_timeout_sec,
                )

    async def upload_file(self, source_path, target_path) -> None:
        await self._upload(Path(source_path), target_path, False)

    async def upload_dir(self, source_dir, target_dir) -> None:
        await self._upload(Path(source_dir), target_dir, True)

    async def _download(
        self, source: str, target: Path, service: str, directory: bool
    ) -> None:
        if service not in self._services or not source.startswith("/"):
            raise ValueError("Unknown service or non-absolute transfer source")
        with self._scratch() as tmp:
            archive = Path(tmp) / "transfer.tar"
            tar_cmd = shlex.join([
                "tar",
                "cf",
                "-",
                "-C",
                source if directory else str(Path(source).parent),
                "." if directory else Path(source).name,
            ])
            # Large verifier logs (hundreds of MB) dropped kubectl's websocket through a remote
            # API server: compress the stream when the container has gzip, and read a dropped
            # stream again. tarfile.open below reads plain and gzip archives alike.
            argv = [
                "sh",
                "-c",
                f"if command -v gzip >/dev/null 2>&1; then {tar_cmd} | gzip -1; "
                f"else {tar_cmd}; fi",
            ]
            for attempt in range(1, TRANSFER_ATTEMPTS + 1):
                try:
                    with archive.open("wb") as output:
                        await self._run(
                            self._kubectl(
                                "exec", self._object(service), "-c", "task", "--", *argv
                            ),
                            stdout=output,
                            timeout=self.transfer_timeout_sec,
                        )
                    break
                except RuntimeError:
                    if attempt == TRANSFER_ATTEMPTS:
                        raise
                    await asyncio.sleep(15)
            with tarfile.open(archive) as tar:
                if directory:
                    target.mkdir(parents=True, exist_ok=True)
                    tar.extractall(target, filter="data")
                else:
                    member = tar.getmember(Path(source).name)
                    if not member.isfile():
                        raise ValueError("download_file expects a regular file")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)

    async def download_file(self, source_path, target_path) -> None:
        await self._download(source_path, Path(target_path), "main", False)

    async def download_dir(self, source_dir, target_dir) -> None:
        await self._download(source_dir, Path(target_dir), "main", True)

    async def service_download_file(
        self, source_path, target_path, *, service=None
    ) -> None:
        await self._download(source_path, Path(target_path), service or "main", False)

    async def service_download_dir(
        self, source_dir, target_dir, *, service=None
    ) -> None:
        await self._download(source_dir, Path(target_dir), service or "main", True)
