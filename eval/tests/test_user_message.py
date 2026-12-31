import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents"))

from claude_code_offline import ClaudeCode, ClaudeCodeOffline  # noqa: E402
from codex_offline import CodexOffline  # noqa: E402
from user_message import UserMessageOptions, compose  # noqa: E402

NOTE = "{cpus} CPUs, {memory}, {gpus}, {time}."


def environment(cpus=12, memory_mb=32768, gpus=0):
    return SimpleNamespace(task_env_config=SimpleNamespace(cpus=cpus, memory_mb=memory_mb, gpus=gpus))


class ComposeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        task = self.root / "task"
        task.mkdir()
        (task / "task.toml").write_text("[agent]\ntimeout_sec = 28800.0\n")
        self.trial = self.root / "trial"
        self.trial.mkdir()
        self.write_config(agent_timeout_multiplier=0.25)

    def tearDown(self):
        self.tmp.cleanup()

    def write_config(self, **config):
        config = {"task": {"path": str(self.root / "task")}, **config}
        (self.trial / "config.json").write_text(json.dumps(config))

    def compose(self, env=None, **options):
        return compose("Task body\n", UserMessageOptions(**options), env or environment(), self.trial)

    def test_note_then_suffix_after_blank_lines(self):
        self.assertEqual(
            self.compose(run_note=NOTE, user_prompt_suffix="Use subagents."),
            "Task body\n\n12 CPUs, 32 GiB, no GPU, 2 hours.\n\nUse subagents.",
        )

    def test_persistence_note_follows_the_task_track(self):
        prompts = Path(__file__).resolve().parents[1] / "prompts"
        for track in ("research", "engineering"):
            with self.subTest(track=track):
                (self.root / "task" / "task.toml").write_text(
                    f'[agent]\ntimeout_sec = 28800.0\n\n[metadata]\ntrack = "{track}"\n')
                note = (prompts / f"persistence-{track}.md").read_text().strip()
                self.assertEqual(self.compose(persistence=True), f"Task body\n\n{note}")
                # both arms get the same note, and it sits before the arm prompt
                composed = self.compose(run_note=NOTE, user_prompt_suffix="Use subagents.",
                                        persistence=True)
                self.assertEqual(composed.split("\n\n"),
                                 ["Task body", "12 CPUs, 32 GiB, no GPU, 2 hours.", note,
                                  "Use subagents."])
                self.assertNotIn(note, self.compose(run_note=NOTE))
        (self.root / "task" / "task.toml").write_text(
            '[agent]\ntimeout_sec = 28800.0\n\n[metadata]\ntrack = "other"\n')
        with self.assertRaisesRegex(ValueError, "persistence note"):
            self.compose(persistence=True)

    def test_instruction_unchanged_without_options(self):
        self.assertEqual(self.compose(), "Task body\n")

    def test_budget_follows_harbor_rules(self):
        self.write_config(agent={"override_timeout_sec": 3600, "max_timeout_sec": 1800})
        self.assertEqual(self.compose(run_note="{time}"), "Task body\n\n30 minutes")
        self.write_config(timeout_multiplier=0.125)
        self.assertEqual(self.compose(run_note="{time}"), "Task body\n\n1 hour")
        self.write_config(agent_timeout_multiplier=None, timeout_multiplier=None)
        self.assertEqual(self.compose(run_note="{time}"), "Task body\n\n8 hours")

    def test_memory_not_whole_gib_and_missing_resources(self):
        self.assertEqual(self.compose(environment(8, 1536, 2), run_note="{memory}, {gpus}"),
                         "Task body\n\n1536 MiB, 2 GPUs")
        with self.assertRaises(ValueError):
            self.compose(environment(None, 1024), run_note=NOTE)


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def test_harbor_preflight_accepts_the_options_and_keeps_them_off_the_cli(self):
        options = {"run_note": NOTE, "user_prompt_suffix": "Use subagents."}
        for agent in (ClaudeCodeOffline, CodexOffline):
            agent.preflight(options)
        with tempfile.TemporaryDirectory() as logs:
            agent = ClaudeCodeOffline(logs_dir=Path(logs), model_name="m", **options)
            self.assertNotIn("Use subagents", agent.build_cli_flags())

    async def test_run_sends_the_composed_message(self):
        with tempfile.TemporaryDirectory() as logs:
            agent = ClaudeCodeOffline(logs_dir=Path(logs), model_name="m", user_prompt_suffix="Use subagents.")
            with mock.patch.object(ClaudeCode, "run", autospec=True) as run:
                await agent.run("Task body\n", environment=None, context=None)
        self.assertEqual(run.call_args.args[1], "Task body\n\nUse subagents.")


if __name__ == "__main__":
    unittest.main()
