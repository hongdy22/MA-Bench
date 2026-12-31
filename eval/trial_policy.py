"""Shared trial inclusion rules for single-arm summaries and paired comparisons."""
import re
import tomllib
from pathlib import Path

from reward_contract import OUT_OF_RANGE

ARM_KEY = "MA_BENCH_ARM"
TEAMS_KEY = "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"
EXIT_RE = re.compile(r"\bexit(?: code)?[ :=]+(\d+)\b", re.IGNORECASE)
START_FAILURES = {"RuntimeError", "EnvironmentStartTimeoutError"}


def _codex_arm(cfg, trials_dir):
    """Read only the agent switches. Other TOML sections may also set enabled."""
    if isinstance(cfg, str) and cfg:
        try:
            path = Path(cfg)
            if not path.exists():
                # The old launcher stored a temporary filename. Limit inference
                # to its naming schemes and the recorded original job layout.
                legacy = (path.match("ma-bench-codex.*.toml") or
                          path.match("ma-bench-codex.*/config.toml"))
                parts = Path(trials_dir).parts if isinstance(trials_dir, str) else ()
                if legacy and len(parts) >= 3 and parts[-3] == "jobs" and parts[-2] in ("single", "multi"):
                    return parts[-2]
                return "unknown"
            if not path.is_file():
                return "unknown"
            cfg = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "unknown"
    if not isinstance(cfg, dict):
        return "unknown"
    agents = cfg.get("agents", {})
    if isinstance(agents, dict) and "enabled" in agents:
        if agents["enabled"] is False:
            return "single"
        if agents["enabled"] is True:
            return "multi"
        return "unknown"
    features = cfg.get("features", {})
    if isinstance(features, dict):
        for name in ("multi_agent_v2", "multi_agent"):
            flag = features.get(name)
            if flag is True or (isinstance(flag, dict) and flag.get("enabled") is True):
                return "multi"
    return "unknown"


def trial_arm(config):
    """Return the configured architecture, independent of input directory names."""
    agent = config.get("agent") or {}
    kwargs = agent.get("kwargs") or {}
    env = agent.get("env") or {}
    name = str(agent.get("name") or agent.get("import_path") or "").lower()
    disabled = kwargs.get("disallowed_tools") or []
    if isinstance(disabled, str):
        disabled = re.split(r"[,\s]+", disabled)
    if "codex" in name or ("config" in kwargs and not name):
        mode = _codex_arm(kwargs.get("config"), config.get("trials_dir"))
    elif isinstance(disabled, list) and "Task" in disabled:
        mode = "single"
    elif "claude" in name or TEAMS_KEY in env:
        mode = "multi"
    else:
        mode = "unknown"

    # Older Codex Team runs have the same feature flags as MA. Recognize the
    # shipped Team prompt in either placement only after checking delegation.
    team = str(env.get(TEAMS_KEY, "")).lower() in ("1", "true", "on") or any(
        str(kwargs.get(key, "")).startswith(("Use Codex to lead an agent team ",
                                             "Use Claude Code to lead an agent team "))
        for key in ("user_prompt_suffix", "append_system_prompt"))
    if mode == "multi" and team:
        mode = "team"
    if ARM_KEY in env and env[ARM_KEY] != mode:
        return "unknown"
    return mode


class TrialIndex:
    """One index per report, shared across both sides of a comparison."""

    def __init__(self):
        self.seen = {}

    def add(self, path, result, config):
        keys = [("path", str(Path(path).resolve()))]
        # Harbor's TrialResult.id survives copying an archive to another path.
        uid = result.get("id") or result.get("trial_id")
        if uid:
            keys.append(("id", str(uid)))
        # Regrading gives the same agent run a new verifier trial UUID.
        source = config.get("source_trial") or {}
        if source.get("action") == "regrade" and source.get("trial_id"):
            keys.append(("id", str(source["trial_id"])))
        for key in set(keys):
            if key in self.seen:
                raise ValueError(f"duplicate trial ({key[0]}): {self.seen[key]} and {path}")
            self.seen[key] = path


def outcome(trial, result, rewards):
    """Classify a normalized reward before applying the human review policy."""
    exc = result.get("exception_info") or {}
    etype = exc.get("exception_type") or ""
    if etype in START_FAILURES and not result.get("agent_execution"):
        return "env", "environment did not start"
    # Harbor appends the command after its exit status, so inspect the first code only.
    match = EXIT_RE.search(exc.get("exception_message") or "")
    if match and match.group(1) in ("137", "143"):
        return "env", f"agent killed from outside ({match.group(1)})"
    if rewards["grader_failed"]:
        if rewards["fault"] == OUT_OF_RANGE:
            return "env", "reward outside [0, 1] (contract violation)"
        return "env", f"grader reported its own fault ({rewards['fault']})"
    if rewards["reward"] is None:
        log = Path(trial) / "trial.log"
        if log.is_file() and "Not enough resources" in log.read_text(errors="replace"):
            return "env", "verifier got no slot"
        return "env", "no reward"
    if etype in ("", "AgentTimeoutError"):
        return "valid", ""
    return "model", etype
