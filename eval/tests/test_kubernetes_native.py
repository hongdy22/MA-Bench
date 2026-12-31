"""Offline tests. No Kubernetes credentials, model calls, builds, or pushes."""

import asyncio
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "environments"))
from harbor.environments.base import ExecResult
from harbor.environments.factory import EnvironmentFactory
from harbor.models.task.config import EnvironmentConfig, NetworkPolicy
from harbor.models.trial.config import AgentConfig, EnvironmentConfig as RuntimeConfig
from harbor.models.trial.paths import TrialPaths
from kubernetes_native import (
    KubernetesEnvironment,
    UnsupportedCompose,
    _bytes,
    _seconds,
)


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ["MA_BENCH_SCRATCH"])
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "Dockerfile").write_text("FROM debian:bookworm-slim\n")

    def make(self, role="agent", **kwargs):
        return KubernetesEnvironment(
            environment_dir=self.root,
            environment_name="test-task",
            session_id="trial__env" if role == "agent" else "trial__verifier__grade",
            trial_paths=TrialPaths(self.root / "trial"),
            task_env_config=EnvironmentConfig(cpus=8, memory_mb=32768),
            **kwargs,
        )

    def project(self):
        return {
            "services": {
                "main": {"image": "debian:bookworm-slim", "networks": {"front": None}},
                "reference": {
                    "image": "debian:bookworm-slim",
                    "networks": {"front": None, "back": None},
                },
                "original": {
                    "image": "debian:bookworm-slim",
                    "networks": {"back": None},
                },
            },
            "networks": {"front": {"internal": True}, "back": {"internal": True}},
        }

    def test_sizes_and_durations(self):
        self.assertEqual(_bytes(32768 * 1024**2), 32 * 1024**3)
        self.assertEqual(_bytes("4g"), 4 * 1024**3)
        self.assertEqual(_bytes("512MiB"), 512 * 1024**2)
        self.assertEqual(_seconds("1m30s"), 90)
        self.assertEqual(_seconds("500ms"), 1)

    def test_harbor_factory_contract(self):
        env = EnvironmentFactory.create_environment_from_config(
            config=RuntimeConfig(import_path="kubernetes_native:KubernetesEnvironment"),
            environment_dir=self.root,
            environment_name="test",
            session_id="trial__env",
            trial_paths=TrialPaths(self.root / "trial"),
            task_env_config=EnvironmentConfig(cpus=8, memory_mb=32768),
        )
        self.assertEqual(env.type(), "kubernetes")
        self.assertTrue(env.capabilities.docker_compose)
        self.assertFalse(env.capabilities.network_allowlist)

    def test_compose_topology_preserved_without_privileged_pods(self):
        env = self.make()
        env._validate_compose(self.project())
        docs = env.manifests()
        pods = {d["metadata"]["name"]: d for d in docs if d["kind"] == "Pod"}
        self.assertEqual(set(pods), {"main", "reference", "original"})
        for pod in pods.values():
            self.assertEqual(len(pod["spec"]["containers"]), 1)
            self.assertFalse(pod["spec"]["automountServiceAccountToken"])
            self.assertFalse(
                pod["spec"]["containers"][0]["securityContext"]["privileged"]
            )
            self.assertNotIn("hostNetwork", pod["spec"])
        main = pods["main"]["spec"]["containers"][0]
        self.assertEqual(main["resources"]["requests"], main["resources"]["limits"])
        self.assertEqual(main["resources"]["limits"]["memory"], str(32 * 1024**3))
        policies = {
            d["metadata"]["name"]: d["spec"]
            for d in docs
            if d["kind"] == "NetworkPolicy"
        }
        peers = policies["main"]["egress"][0]["to"]
        self.assertEqual(
            {x["podSelector"]["matchLabels"]["ma-bench/service"] for x in peers},
            {"main", "reference"},
        )
        self.assertTrue(all("namespaceSelector" not in peer for peer in peers))
        self.assertEqual(policies["default-deny"]["egress"], [])
        self.assertNotEqual(env.namespace, self.make().namespace)

    def test_verifier_cannot_inherit_agent_proxy_egress(self):
        rule = {"to": [{"ipBlock": {"cidr": "192.0.2.1/32"}}], "ports": [{"port": 443}]}
        env = self.make(
            role="verifier",
            agent_egress_rules=[rule],
            model_egress_on_isolated_agent=True,
        )
        env._validate_compose(self.project())
        policies = {
            d["metadata"]["name"]: d["spec"]
            for d in env.manifests()
            if d["kind"] == "NetworkPolicy"
        }
        self.assertEqual(policies["main"]["egress"], [])
        self.assertEqual(policies["main"]["ingress"], [])
        self.assertNotIn(
            {"podSelector": {"matchLabels": {"ma-bench/service": "main"}}},
            policies["reference"]["egress"][0]["to"],
        )

    def test_no_network_removes_dns_and_peer_access(self):
        env = self.make(network_policy=NetworkPolicy(network_mode="no-network"))
        env._validate_compose(self.project())
        policy = next(
            d["spec"]
            for d in env.manifests()
            if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "main"
        )
        self.assertEqual(policy["egress"], [])
        self.assertEqual(policy["ingress"], [])

    def test_allowlist_is_not_silently_accepted(self):
        with self.assertRaisesRegex(ValueError, "allowlist"):
            self.make(
                network_policy=NetworkPolicy(
                    network_mode="allowlist", allowed_hosts=["example.com"]
                )
            )

    def test_unsupported_fields_and_conflicting_limits_fail_closed(self):
        cases = [
            {"privileged": True},
            {"network_mode": "host"},
            {"pids_limit": 512},
            {"init": True},
            {"cpus": 16},
            {"volumes": ["/var/run/docker.sock:/var/run/docker.sock"]},
            {"tmpfs": ["/tmp:rw,nosuid,size=512m,mode=1777"]},
            {"security_opt": ["systempaths=unconfined"]},
        ]
        for fields in cases:
            with self.subTest(fields=fields), self.assertRaises(UnsupportedCompose):
                project = self.project()
                project["services"]["main"].update(fields)
                self.make()._validate_compose(project)

    def test_dependency_cycle_and_missing_healthcheck_rejected(self):
        project = self.project()
        project["services"]["main"]["depends_on"] = {
            "reference": {"condition": "service_healthy"}
        }
        with self.assertRaisesRegex(UnsupportedCompose, "healthcheck"):
            self.make()._validate_compose(project)
        project["services"]["main"]["depends_on"]["reference"]["condition"] = (
            "service_started"
        )
        project["services"]["reference"]["depends_on"] = {
            "main": {"condition": "service_started"}
        }
        with self.assertRaisesRegex(UnsupportedCompose, "Cyclic"):
            self.make()._validate_compose(project)

    def test_healthcheck_maps_to_exec_readiness(self):
        project = self.project()
        project["services"]["original"]["healthcheck"] = {
            "test": ["CMD-SHELL", "test -f /ready"],
            "interval": "5s",
            "retries": 60,
        }
        env = self.make()
        env._validate_compose(project)
        pod = next(
            d
            for d in env.manifests()
            if d["kind"] == "Pod" and d["metadata"]["name"] == "original"
        )
        self.assertEqual(
            pod["spec"]["containers"][0]["readinessProbe"]["exec"]["command"],
            ["/bin/sh", "-c", "test -f /ready"],
        )

    async def test_start_failure_deletes_namespace(self):
        env = self.make()
        env._render = AsyncMock(return_value=self.project())
        env._build_images = AsyncMock()
        env._run = AsyncMock(
            return_value=ExecResult(stdout="", stderr="", return_code=0)
        )
        env._apply = AsyncMock(side_effect=RuntimeError("admission rejected"))
        env.stop = AsyncMock()
        with self.assertRaisesRegex(RuntimeError, "admission"):
            await env.start()
        env.stop.assert_awaited_once_with(delete=True)

    async def test_pod_over_namespace_quota_waits_for_room(self):
        env = self.make()
        quota = RuntimeError('kubectl failed (1): pods "main-x" is forbidden: exceeded quota')
        env._apply = AsyncMock(side_effect=[quota, quota, None])
        sleep = AsyncMock()
        original, asyncio.sleep = asyncio.sleep, sleep
        try:
            await env._apply_pod({"kind": "Pod"})
        finally:
            asyncio.sleep = original
        self.assertEqual(env._apply.await_count, 3)
        self.assertEqual(sleep.await_count, 2)
        env._apply = AsyncMock(side_effect=RuntimeError("admission rejected"))
        with self.assertRaisesRegex(RuntimeError, "admission"):
            await env._apply_pod({"kind": "Pod"})
        env._apply.assert_awaited_once()
        env.startup_timeout_sec = 0
        env._apply = AsyncMock(side_effect=quota)
        with self.assertRaisesRegex(RuntimeError, "exceeded quota"):
            await env._apply_pod({"kind": "Pod"})

    async def test_cancelled_namespace_creation_is_cleaned_up(self):
        env = self.make()
        env._render = AsyncMock(return_value=self.project())
        env._build_images = AsyncMock()
        env._run = AsyncMock(side_effect=asyncio.CancelledError())
        env.stop = AsyncMock()
        with self.assertRaises(asyncio.CancelledError):
            await env.start()
        self.assertTrue(env._created)
        env.stop.assert_awaited_once_with(delete=True)

    async def test_preflight_fails_before_build_or_namespace_creation(self):
        env = self.make()
        project = self.project()
        project["services"]["main"]["pids_limit"] = 256
        env._render = AsyncMock(return_value=project)
        env._build_images, env._run = AsyncMock(), AsyncMock()
        with self.assertRaises(UnsupportedCompose):
            await env.start()
        env._build_images.assert_not_awaited()
        env._run.assert_not_awaited()

    async def test_stop_checks_namespace_ownership(self):
        env = self.make()
        env._created = True
        env._snapshot = AsyncMock()
        env._run = AsyncMock(
            return_value=ExecResult(
                stdout=json.dumps(
                    {"metadata": {"labels": {"ma-bench/owner": "someone-else"}}}
                ),
                return_code=0,
            )
        )
        with self.assertRaisesRegex(RuntimeError, "another run"):
            await env.stop()
        self.assertEqual(env._run.await_count, 1)

    async def test_binary_file_transfer_uses_streams_not_utf8(self):
        env = self.make()
        env._services = {"main": {}}
        # Replace only the transport; exercise the actual tar/subprocess paths.
        env._kubectl = lambda *args, **kw: list(args[args.index("--") + 1 :])
        source = self.root / "source.bin"
        source.write_bytes(bytes(range(256)) * 100)
        remote = self.root / "remote" / "payload.bin"
        await env.upload_file(source, str(remote))
        output = self.root / "result.bin"
        await env.download_file(str(remote), output)
        self.assertEqual(output.read_bytes(), source.read_bytes())

    async def test_download_rejects_tar_traversal(self):
        env = self.make()
        env._services = {"main": {}}

        async def fake(command, **kwargs):
            with tarfile.open(fileobj=kwargs["stdout"], mode="w") as archive:
                item = tarfile.TarInfo("../escape")
                item.size = 1
                archive.addfile(item, io.BytesIO(b"x"))
            return ExecResult(return_code=0)

        env._run = fake
        with self.assertRaises(tarfile.TarError):
            await env.download_dir("/logs", self.root / "out")
        self.assertFalse((self.root / "escape").exists())

    async def test_download_is_compressed_and_a_dropped_stream_is_read_again(self):
        env = self.make()
        env._services = {"main": {}}
        # Replace only the transport; the real sh/tar/gzip and tarfile paths run.
        env._kubectl = lambda *args, **kw: list(args[args.index("--") + 1 :])
        remote = self.root / "remote"
        (remote / "cases").mkdir(parents=True)
        (remote / "cases" / "log.txt").write_text("x" * 200000)
        attached, commands = env._run, []

        async def drops_once(command, **kwargs):
            commands.append(command)
            if len(commands) == 1:
                raise RuntimeError("kubectl failed (1): websocket: close 1006 (abnormal closure)")
            return await attached(command, **kwargs)

        env._run = drops_once
        with unittest.mock.patch("kubernetes_native.asyncio.sleep", AsyncMock()):
            await env.download_dir(str(remote), self.root / "out")
        self.assertEqual((self.root / "out" / "cases" / "log.txt").read_text(), "x" * 200000)
        self.assertEqual(len(commands), 2)
        self.assertIn("gzip -1", commands[-1][-1])

    async def test_verifier_test_run_is_detached_and_polled(self):
        env = self.make(role="verifier")
        env._services = {"main": {}}
        calls = []
        replies = iter([
            ExecResult(stdout="started\n", stderr="", return_code=0),  # launch
            ExecResult(stdout="", stderr="", return_code=0),  # still running
            ExecResult(stdout="", stderr="websocket: close 1006", return_code=1),  # probe dropped
            ExecResult(stdout="3\n", stderr="", return_code=0),  # exit status
            ExecResult(stdout="out", stderr="", return_code=0),
            ExecResult(stdout="err", stderr="", return_code=0),
            ExecResult(stdout="", stderr="", return_code=0),  # cleanup
        ])

        async def fake(command, **kwargs):
            calls.append(command)
            return next(replies)

        env._run = fake
        with unittest.mock.patch("kubernetes_native.asyncio.sleep", AsyncMock()):
            result = await env.service_exec(
                "(/tests/test.sh) > /logs/verifier/test-stdout.txt 2>&1"
            )
        self.assertEqual((result.return_code, result.stdout, result.stderr), (3, "out", "err"))
        self.assertEqual(len(calls), 7)
        launch = " ".join(calls[0])
        self.assertIn("setsid sh -c", launch)
        self.assertIn("/tests/test.sh", launch)
        self.assertNotIn("setsid", " ".join(calls[1]))  # probes are short execs

    async def test_short_commands_stay_attached(self):
        env = self.make(role="verifier")
        env._services = {"main": {}}
        env._run = AsyncMock(return_value=ExecResult(stdout="", stderr="", return_code=0))
        await env.service_exec("chmod +x /tests/test.sh")
        await env.service_exec("true", timeout_sec=60)
        self.assertEqual(env._run.await_count, 2)
        self.assertNotIn("setsid", " ".join(env._run.await_args.args[0]))
        agent = self.make()
        agent._services = {"main": {}}
        agent._run = AsyncMock(return_value=ExecResult(stdout="", stderr="", return_code=0))
        await agent.service_exec("echo > /logs/verifier/test-stdout.txt")  # not a verifier
        self.assertNotIn("setsid", " ".join(agent._run.await_args.args[0]))

    async def test_diagnostic_snapshot_omits_environment_values(self):
        env = self.make()
        env._run = AsyncMock(
            return_value=ExecResult(
                return_code=0,
                stdout=json.dumps(
                    {
                        "items": [
                            {
                                "metadata": {"name": "main"},
                                "status": {"phase": "Failed", "reason": "Evicted"},
                                "spec": {
                                    "containers": [
                                        {
                                            "image": "test",
                                            "env": [
                                                {"name": "AUTH", "value": "do-not-copy"}
                                            ],
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                ),
            )
        )
        await env._snapshot()
        report = next(
            (env.trial_paths.trial_dir / "kubernetes").glob("*.json")
        ).read_text()
        self.assertIn("Evicted", report)
        self.assertNotIn("do-not-copy", report)

    async def test_agent_proxy_requires_opt_in_for_compose_none(self):
        project = {"services": {"main": {"image": "test", "network_mode": "none"}}}
        rule = {"to": [{"ipBlock": {"cidr": "192.0.2.1/32"}}], "ports": [{"port": 443}]}
        for enabled in (False, True):
            env = self.make(
                agent_egress_rules=[rule], model_egress_on_isolated_agent=enabled
            )
            env._validate_compose(project)
            policy = next(
                d["spec"]
                for d in env.manifests()
                if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "main"
            )
            self.assertEqual(policy["egress"], [rule] if enabled else [])

    def test_launcher_selects_kubernetes_profile_and_keeps_arm_flags(self):
        binary = self.root / "uv"
        binary.write_text(
            f"#!{sys.executable}\nimport json,sys,os\n"
            "if 'python' in sys.argv:\n"
            " i=sys.argv.index('python'); os.execv(sys.executable,[sys.executable,*sys.argv[i+1:]])\n"
            "print(json.dumps({'args':sys.argv[1:],'path':os.environ['PYTHONPATH'],'tmp':os.environ['TMPDIR']}))\n"
        )
        binary.chmod(0o755)
        env = {**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}"}
        repo = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [
                "bash",
                str(repo / "eval/run.sh"),
                "multi",
                "--backend",
                "kubernetes",
                "-m",
                "test-model",
                "--teams",
                "on",
                "--",
                "-n",
                "20",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        record = json.loads(result.stdout)
        self.assertIn("MA_BENCH_ARM=team", record["args"])
        # --agent-time (default 14400 s) runs on a copy of the profile with the agent spelled out
        import yaml
        config = record["args"][record["args"].index("-c") + 1]
        self.assertTrue(config.startswith(os.environ["MA_BENCH_SCRATCH"]))
        copy = yaml.safe_load(Path(config).read_text())
        profile = yaml.safe_load((repo / "eval/job.kubernetes.yaml").read_text())
        self.assertEqual(copy["environment"], profile["environment"])
        self.assertEqual(copy["agents"], [{"name": "claude_code_offline:ClaudeCodeOffline",
                                           "model_name": "test-model", "override_timeout_sec": 14400.0}])
        self.assertNotIn("-a", record["args"])
        result = subprocess.run(
            ["bash", str(repo / "eval/run.sh"), "multi", "--backend", "kubernetes",
             "-m", "test-model", "--agent-time", "task"],
            env=env, capture_output=True, text=True, check=True,
        )
        args = json.loads(result.stdout)["args"]
        self.assertIn(str(repo / "eval/job.kubernetes.yaml"), args)
        self.assertEqual(args[args.index("-a") + 1], "claude_code_offline:ClaudeCodeOffline")
        from harbor.cli.utils import parse_env_vars, parse_kwargs
        from trial_policy import trial_arm
        for arm, flags, features in (
            ("single", [], {"agents": {"enabled": False}}),
            ("multi", [], {"features": {"multi_agent_v2": True}}),
            ("multi", ["--hint-file", "agent-team.md"], {"features": {"multi_agent_v2": True}}),
            ("multi", ["--codex-multi", "off"], {"agents": {"enabled": False}}),
            ("multi", ["--codex-multi", "v1", "--codex-version", "0.151.0"],
             {"features": {"multi_agent": True, "multi_agent_v2": False}}),
        ):
            result = subprocess.run(
                ["bash", str(repo / "eval/run.sh"), arm, "--backend", "kubernetes",
                 "-m", "test-model", "--agent", "codex", *flags],
                env=env, capture_output=True, text=True, check=True,
            )
            args = json.loads(result.stdout)["args"]
            job = yaml.safe_load(Path(args[args.index("-c") + 1]).read_text())
            self.assertEqual(job["agents"][0]["name"], "codex_offline:CodexOffline")
            label = "single" if "agents" in features else "multi"
            if "agent-team.md" in flags:
                label = "team"
            self.assertIn(f"MA_BENCH_ARM={label}", args)
            kwargs = parse_kwargs([args[i + 1] for i, a in enumerate(args) if a == "--ak"])
            agent_env = parse_env_vars([args[i + 1] for i, a in enumerate(args) if a == "--ae"])
            agent = AgentConfig(**job["agents"][0], kwargs=kwargs, env=agent_env)
            self.assertEqual(trial_arm({"agent": json.loads(agent.model_dump_json())}), label)
            self.assertEqual(json.loads(agent.model_dump_json())["kwargs"]["config"], features)
            # both arms get a prompt file: multi-agent-v4 for multi, the shared
            # discipline paragraphs for single
            name = "multi-agent-v4.md" if arm == "multi" else "discipline.md"
            if label == "team":
                name = "agent-team.md"
            expected = (repo / "eval/prompts" / name).read_text().strip()
            for k, v in (("{harness}", "Codex"), ("{spawn_tool}", "spawn_agent tool"),
                         ("{name_field}", "task_name"), ("{message_tool}", "send_message")):
                expected = expected.replace(k, v)
            suffix = next(a for a in args if a.startswith("user_prompt_suffix="))
            self.assertEqual(suffix.split("=", 1)[1], expected)
            self.assertTrue(any(a.startswith("run_note=") for a in args))
            self.assertIn("reasoning_effort=xhigh", args)
        # v1 is silently ignored by codex 0.162.1+, so run.sh refuses it there
        refused = subprocess.run(
            ["bash", str(repo / "eval/run.sh"), "multi", "--backend", "kubernetes",
             "-m", "test-model", "--agent", "codex", "--codex-multi", "v1"],
            env=env, capture_output=True, text=True,
        )
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("has no effect on codex", refused.stderr)
        expected_cc_multi = (repo / "eval/prompts/multi-agent-v4.md").read_text().strip()
        for k, v in (("{harness}", "Claude Code"), ("{spawn_tool}", "Agent tool"),
                     ("{name_field}", "name"), ("{message_tool}", "SendMessage")):
            expected_cc_multi = expected_cc_multi.replace(k, v)
        self.assertIn(f"user_prompt_suffix={expected_cc_multi}", record["args"])
        self.assertFalse(any(a.startswith("append_system_prompt=") for a in record["args"]))
        single = subprocess.run(
            ["bash", str(repo / "eval/run.sh"), "single", "--backend", "kubernetes", "-m", "test-model"],
            env=env, capture_output=True, text=True, check=True,
        )
        args = json.loads(single.stdout)["args"]
        self.assertIn("MA_BENCH_ARM=single", args)
        suffix = next(a for a in args if a.startswith("user_prompt_suffix="))
        self.assertEqual(suffix.split("=", 1)[1],
                         (repo / "eval/prompts/discipline.md").read_text().strip())
        self.assertIn("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0", record["args"])
        note = next(a for a in record["args"] if a.startswith("run_note="))
        self.assertIn("{cpus} CPU cores, {memory} of memory, {gpus} and {time}", note)
        self.assertIn("There is no internet access", note)
        self.assertNotIn("{network}", note)
        self.assertIn(str(repo / "eval/environments"), record["path"])
        result = subprocess.run(
            ["bash", str(repo / "eval/run.sh"), "multi", "--backend", "kubernetes",
             "-m", "test-model", "--hint-at", "system"],
            env=env, capture_output=True, text=True, check=True,
        )
        args = json.loads(result.stdout)["args"]
        self.assertIn(f"append_system_prompt={expected_cc_multi}", args)
        self.assertFalse(any(a.startswith("user_prompt_suffix=") for a in args))
        self.assertEqual(record["tmp"], os.environ["MA_BENCH_SCRATCH"])
        result = subprocess.run(
            [
                "bash",
                str(repo / "eval/run.sh"),
                "single",
                "--backend",
                "kubernetes",
                "--sse-shim",
                "-m",
                "test-model",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("cluster-reachable relay", result.stderr)
        # --online-install must reject offline-only defaults (--persist on, --cmd-mem-limit 24)
        for bad_flags in (
            ["--online-install", "--run-note", "off", "--hint-at", "system", "--cmd-mem-limit", "off"],
            ["--online-install", "--run-note", "off", "--hint-at", "system", "--persist", "off"],
        ):
            bad = subprocess.run(
                ["bash", str(repo / "eval/run.sh"), "multi", "--backend", "kubernetes",
                 "-m", "test-model", *bad_flags],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad.returncode, 2)
            self.assertIn("--persist off", bad.stderr)
            self.assertIn("--cmd-mem-limit off", bad.stderr)
        ok = subprocess.run(
            ["bash", str(repo / "eval/run.sh"), "multi", "--backend", "kubernetes",
             "-m", "test-model", "--online-install", "--run-note", "off",
             "--persist", "off", "--hint-at", "system", "--cmd-mem-limit", "off"],
            env=env, capture_output=True, text=True, check=True,
        )
        ok_args = json.loads(ok.stdout)["args"]
        self.assertFalse(any("CLAUDE_CODE_SHELL_PREFIX" in a for a in ok_args))
        self.assertFalse(any(a == "persistence=true" for a in ok_args))


POOLS = {
    "agent-std": ["pool-a-std-1", "pool-a-std-2"],
    "agent-ext": ["pool-a-ext-1"],
    "verifier-std": ["pool-v-std-1"],
    "verifier-ext": ["pool-v-ext-1"],
}


class PoolModeTests(unittest.IsolatedAsyncioTestCase):
    """Pre-built pool namespaces: no namespace lifecycle, admission-compatible policies."""

    setUp, make, project = AdapterTests.setUp, AdapterTests.make, AdapterTests.project

    def pool(self, role="agent", **kwargs):
        kwargs.setdefault("lease_dir", str(self.root / "leases"))
        return self.make(role=role, pools=POOLS, **kwargs)

    def test_policies_never_leave_the_namespace(self):
        env = self.pool()
        env._validate_compose(self.project())
        docs = env.manifests()
        for doc in docs:
            if doc["kind"] != "NetworkPolicy":
                continue
            for rule in doc["spec"]["egress"] + doc["spec"]["ingress"]:
                for peer in rule.get("to", []) + rule.get("from", []):
                    self.assertEqual(set(peer), {"podSelector"})
                    self.assertEqual(
                        peer["podSelector"]["matchLabels"]["ma-bench/owner"], env.owner
                    )
            self.assertIn("ma-bench/owner", doc["spec"]["podSelector"]["matchLabels"])
        pods = [d["metadata"]["name"] for d in docs if d["kind"] == "Pod"]
        self.assertTrue(all(name.endswith(env.owner[:10]) for name in pods))
        services = {d["metadata"]["name"] for d in docs if d["kind"] == "Service"}
        self.assertEqual(services, {"main", "reference", "original"})

    def test_verifier_policies_carry_no_rules_and_no_services(self):
        env = self.pool(role="verifier")
        env._validate_compose({"services": {"main": {"image": "x", "network_mode": "none"}}})
        docs = env.manifests()
        for doc in docs:
            if doc["kind"] == "NetworkPolicy":
                self.assertEqual(doc["spec"]["egress"], [])
                self.assertEqual(doc["spec"]["ingress"], [])
        self.assertFalse([d for d in docs if d["kind"] == "Service"])

    def test_configured_egress_rules_are_refused(self):
        rule = {"to": [{"ipBlock": {"cidr": "192.0.2.1/32"}}]}
        with self.assertRaisesRegex(ValueError, "platform gate"):
            self.pool(agent_egress_rules=[rule])

    def test_deviations_need_explicit_opt_in_and_are_recorded(self):
        project = self.project()
        project["services"]["reference"]["pids_limit"] = 256
        project["services"]["reference"]["tmpfs"] = ["/tmp:rw,nosuid,size=512m"]
        with self.assertRaises(UnsupportedCompose):
            self.pool()._validate_compose(project)
        env = self.pool(allow_deviations=["pids_limit", "tmpfs_options"])
        env._validate_compose(project)
        self.assertEqual(len(env.deviations), 2)
        with self.assertRaisesRegex(ValueError, "allow_deviations"):
            self.pool(allow_deviations=["anything"])

    def test_init_shares_the_process_namespace(self):
        project = self.project()
        project["services"]["main"]["init"] = True
        env = self.pool()
        env._validate_compose(project)
        main = next(
            d for d in env.manifests() if d["kind"] == "Pod"
            and d["metadata"]["labels"]["ma-bench/service"] == "main"
        )
        self.assertTrue(main["spec"]["shareProcessNamespace"])

    def test_extended_capabilities_select_the_extended_pool(self):
        env = self.pool(role="verifier")
        env._validate_compose({"services": {"main": {
            "image": "x", "network_mode": "none", "cap_add": ["SYS_ADMIN"],
            "security_opt": ["seccomp=unconfined", "systempaths=unconfined"]}}})
        self.assertEqual(env._pool_class(), "verifier-ext")
        self.assertTrue(env._lo_only and env._fresh_proc)
        main = next(d for d in env.manifests() if d["kind"] == "Pod")
        security = main["spec"]["containers"][0]["securityContext"]
        self.assertEqual(security["appArmorProfile"], {"type": "Unconfined"})
        self.assertNotIn("hostUsers", main["spec"])
        plain = self.pool()
        plain._validate_compose({"services": {"main": {
            "image": "x", "security_opt": ["no-new-privileges:true"]}}})
        self.assertEqual(plain._pool_class(), "agent-std")
        with self.assertRaisesRegex(UnsupportedCompose, "SYS_ADMIN"):
            self.pool()._validate_compose({"services": {"main": {
                "image": "x", "security_opt": ["systempaths=unconfined"]}}})

    async def test_loopback_only_exec_enters_the_held_namespace(self):
        env = self.pool(role="verifier")
        env._run = AsyncMock(return_value=ExecResult(stdout="", stderr="", return_code=0))
        env._services, env._lo_only = {"main": {}}, True
        await env.service_exec("true")
        self.assertNotIn("nsenter", " ".join(env._run.await_args.args[0]))  # not before start
        env._lo_active = True
        await env.service_exec("true")
        argv = env._run.await_args.args[0]
        self.assertIn("nsenter", " ".join(argv))

    async def test_leases_pack_and_allow_one_multi_service_per_namespace(self):
        capacity = {"agent-std": 2}
        single = {"services": {"main": {"image": "x"}}}

        async def lease(project):
            env = self.pool(pool_capacity=capacity, lease_timeout_sec=1)
            env._validate_compose(project)
            await env._lease()
            return env

        first = await lease(single)
        self.assertEqual(first.namespace, POOLS["agent-std"][0])
        # a multi-service environment joins a namespace that holds single-service ones
        multi = await lease(self.project())
        self.assertEqual(multi.namespace, POOLS["agent-std"][0])
        # a second multi-service one cannot share that namespace's Service names
        second = await lease(self.project())
        self.assertEqual(second.namespace, POOLS["agent-std"][1])
        filler = await lease(single)
        self.assertEqual(filler.namespace, POOLS["agent-std"][1])
        with self.assertRaises(TimeoutError):  # all four slots taken
            await lease(single)
        for env in (first, multi, second, filler):
            env._release()

    async def test_stop_deletes_only_own_objects_and_keeps_the_namespace(self):
        env = self.pool()
        env._created, env.namespace = True, "pool-a-std-1"
        env._snapshot = AsyncMock()
        env._run = AsyncMock(return_value=ExecResult(stdout="", stderr="", return_code=0))
        await env.stop()
        argv = env._run.await_args.args[0]
        self.assertIn(f"ma-bench/owner={env.owner}", argv)
        self.assertNotIn("namespace", argv)
        self.assertFalse(env._created)

    async def test_snapshots_link_unchanged_files_and_drop_oversized_ones(self):
        from unittest.mock import patch
        from harbor.trial.artifact_handler import ArtifactHandler

        env_dir = self.root / "environment"
        env_dir.mkdir()
        (env_dir / "Dockerfile").write_text("FROM debian:bookworm-slim\n")
        (self.root / "task.toml").write_text('artifacts = ["/app/submission.json"]\n')
        env = KubernetesEnvironment(
            environment_dir=env_dir, environment_name="t", session_id="trial__env",
            trial_paths=TrialPaths(self.root / "trial"),
            task_env_config=EnvironmentConfig(cpus=8, memory_mb=32768),
            pools=POOLS, lease_dir=str(self.root / "leases"),
            snapshot_interval_sec=60, snapshot_max_mb=1)
        payloads = iter([b"same", b"same", b"x" * (2 * 1024**2), b"new"])

        async def fake_download(self, source_env, artifacts_dir, **kwargs):
            (artifacts_dir / "app").mkdir(parents=True, exist_ok=True)
            (artifacts_dir / "app" / "submission.json").write_bytes(next(payloads))

        real_sleep = asyncio.sleep
        with patch.object(ArtifactHandler, "download_artifacts", fake_download), \
                patch("asyncio.sleep", lambda _: real_sleep(0)):
            task = asyncio.create_task(env._artifact_snapshots())
            for _ in range(200):
                await real_sleep(0.01)
                if len(list((self.root / "trial" / "snapshots").glob("*/snapshot.json"))) >= 4:
                    break
            task.cancel()
        snaps = sorted((self.root / "trial" / "snapshots").glob("*/snapshot.json"))
        records = [json.loads(p.read_text()) for p in snaps[:4]]
        first, second = (p.parent / "app" / "submission.json" for p in snaps[:2])
        self.assertEqual(first.stat().st_ino, second.stat().st_ino)  # hard link
        self.assertIn("skipped", records[2])
        self.assertFalse((snaps[2].parent / "app").exists())
        self.assertNotIn("skipped", records[3])

    def test_published_images_are_used_by_digest(self):
        manifest = self.root / "images.json"
        task = self.root.parent.name
        manifest.write_text(json.dumps([{
            "task": task, "role": self.root.name, "service": "main", "status": "pushed",
            "image": "registry.example/x:tag", "repo_digests": ["registry.example/x@sha256:ab"]}]))
        env = self.pool(image_manifest=str(manifest))
        env._services = {"main": {}}
        env._published_images()
        self.assertEqual(env._images["main"], "registry.example/x@sha256:ab")

    def test_verifier_refuses_unbound_or_changed_published_context(self):
        from task_identity import tree_digest
        task = self.root / 'R1-test'
        context = task / 'tests'
        context.mkdir(parents=True)
        (task / 'task.toml').write_text('[task]\nversion="1.0.0"\n')
        (context / 'Dockerfile').write_text('FROM scratch\n')
        grader = context / 'grade.py'
        grader.write_text('original grader\n')
        manifest = self.root / 'images.json'
        row = {'task': task.name, 'role': 'tests', 'service': 'main', 'status': 'pushed',
               'image': 'registry.example/x:tag', 'repo_digests': ['registry.example/x@sha256:' + 'a'*64]}
        env = self.pool(role='verifier', image_manifest=str(manifest))
        env.environment_dir = context
        env._services = {'main': {}}
        manifest.write_text(json.dumps([row]))
        with self.assertRaisesRegex(RuntimeError, 'unbound or stale'):
            env._published_images()
        row['context_sha256'] = tree_digest(context)
        database = {'task': task.name, 'role': 'tests', 'service': 'db', 'status': 'pushed',
                    'image': 'registry.example/db:tag', 'source_image': 'postgres:15',
                    'repo_digests': ['registry.example/db@sha256:' + 'b'*64]}
        env._services['db'] = {}
        manifest.write_text(json.dumps([row, database]))
        env._published_images()
        self.assertEqual(env._images['main'], 'registry.example/x@sha256:' + 'a'*64)
        self.assertEqual(env._images['db'], 'registry.example/db@sha256:' + 'b'*64)
        grader.write_text('changed grader\n')
        with self.assertRaisesRegex(RuntimeError, 'unbound or stale'):
            env._published_images()

    def verifier_with_sidecar(self):
        from task_identity import tree_digest
        task = self.root / 'R1-test'
        context = task / 'tests'
        context.mkdir(parents=True)
        (task / 'task.toml').write_text('[task]\nversion="1.0.0"\n')
        (context / 'Dockerfile').write_text('FROM scratch\n')
        main = {'task': task.name, 'role': 'tests', 'service': 'main', 'status': 'pushed',
                'image': 'registry.example/x:tag', 'context_sha256': tree_digest(context),
                'repo_digests': ['registry.example/x@sha256:' + 'a'*64]}
        sidecar = {'task': task.name, 'role': 'tests', 'service': 'db', 'status': 'pushed',
                   'image': 'registry.example/db:tag', 'source_image': 'postgres:15'}
        manifest = self.root / 'images.json'
        env = self.pool(role='verifier', image_manifest=str(manifest))
        env.environment_dir = context
        env._services = {'main': {}, 'db': {}}
        return env, manifest, main, sidecar

    def test_sidecar_without_digest_runs_by_recorded_tag_but_main_needs_digest(self):
        env, manifest, main, sidecar = self.verifier_with_sidecar()
        manifest.write_text(json.dumps([main, sidecar]))
        env._published_images()
        self.assertEqual(env._images['db'], 'registry.example/db:tag')
        self.assertEqual(env._unpinned, {'db': 'registry.example/db:tag'})
        # A sidecar built from the tests context is the verifier's own code: digest required.
        built = {k: v for k, v in sidecar.items() if k != 'source_image'}
        built['context_sha256'] = main['context_sha256']
        manifest.write_text(json.dumps([main, built]))
        with self.assertRaisesRegex(RuntimeError, 'immutable image digest'):
            env._published_images()
        del main['repo_digests']
        manifest.write_text(json.dumps([main, sidecar]))
        with self.assertRaisesRegex(RuntimeError, 'main: formal verifier needs an immutable'):
            env._published_images()

    def test_tests_tree_is_hashed_once_and_reused_by_the_identity(self):
        import kubernetes_native
        from task_identity import task_identity
        env, manifest, main, sidecar = self.verifier_with_sidecar()
        built = {**sidecar, 'context_sha256': main['context_sha256'],
                 'repo_digests': ['registry.example/db@sha256:' + 'b'*64]}
        del built['source_image']
        manifest.write_text(json.dumps([main, built]))
        calls = []
        original = kubernetes_native.tree_digest
        kubernetes_native.tree_digest = lambda d: calls.append(d) or original(d)
        self.addCleanup(setattr, kubernetes_native, 'tree_digest', original)
        env._published_images()
        self.assertEqual(len(calls), 1)
        cached = env._tree_digests[env.environment_dir.resolve()]
        task = env.environment_dir.parent
        (task / 'instruction.md').write_text('x\n')
        self.assertEqual(task_identity(task, verifier_source_sha256=cached), task_identity(task))

    def test_cpus_above_the_std_limit_select_the_extended_pool(self):
        project = {"services": {"main": {"image": "x"}}}
        env = self.pool(pool_max_cpus={"agent-std": 8, "verifier-std": 8})
        env._validate_compose(project)
        self.assertEqual(env._pool_class(), "agent-std")  # 8 CPUs fit
        env = self.pool(pool_max_cpus={"agent-std": 4, "agent-ext": 16})
        env._validate_compose(project)
        self.assertEqual(env._pool_class(), "agent-ext")
        # A sidecar is a container too.
        env = self.pool(pool_max_cpus={"agent-std": 8}, sidecar_cpus=12)
        env._validate_compose({"services": {"main": {"image": "x"}, "db": {"image": "y"}}})
        self.assertEqual(env._pool_class(), "agent-ext")
        env = self.pool(role="verifier", pool_max_cpus={"verifier-std": 4, "verifier-ext": 4})
        env._validate_compose(project)
        with self.assertRaisesRegex(RuntimeError, "exceeds pool_max_cpus"):
            env._pool_class()
        # Capabilities never fall back to std, whatever its CPU limit.
        env = self.pool(pool_max_cpus={"agent-ext": 4})
        env._validate_compose({"services": {"main": {"image": "x", "cap_add": ["SYS_PTRACE"]}}})
        with self.assertRaisesRegex(RuntimeError, "exceeds pool_max_cpus"):
            env._pool_class()
        with self.assertRaisesRegex(ValueError, "pool_max_cpus"):
            self.pool(pool_max_cpus={"agent-big": 8})
        with self.assertRaisesRegex(ValueError, "pool_max_cpus"):
            self.pool(pool_max_cpus={"agent-std": 0})

    async def test_start_fails_before_building_when_no_class_namespace_exists(self):
        env = self.make(pools={"agent-std": ["pool-a-std-1"]}, pool_max_cpus={"agent-std": 4},
                        lease_dir=str(self.root / "leases"))
        env._render = AsyncMock(return_value={"services": {"main": {"image": "x"}}})
        env._build_images = AsyncMock()
        with self.assertRaisesRegex(RuntimeError, "No agent-ext namespaces configured"):
            await env.start()
        env._build_images.assert_not_called()


if __name__ == "__main__":
    unittest.main()
