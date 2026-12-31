"""The user message an MA-Bench agent receives: the task's fixed instruction.md, then the parts
injected for this run (eval/prompts/), separated by blank lines. instruction.md is never changed.

- `run_note`, the same for both arms: the `## Run` section (prompts/run.md, network sentence
  already inserted by run.sh). Placeholders {cpus},
  {memory}, {gpus} and {time} are filled per trial from the environment actually started
  (after any override_cpus / override_memory_mb) and the agent time budget harbor enforces (the
  task's [agent] timeout_sec, capped by max_timeout_sec, times agent_timeout_multiplier, read
  from the trial's config.json).
- `persistence`, on by default and the same for both arms: prompts/persistence-<track>.md, chosen
  from the task's `[metadata] track`. Research tasks are told the problem is never finished and
  to keep searching; Engineering tasks to keep widening what the implementation covers instead of
  stopping at the first working version. Most trials stop well before the deadline, so this says
  what "done" is not; it never says how the task is scored.
- `user_prompt_suffix`: the arm prompt (prompts/discipline.md for single,
  prompts/multi-agent-v4.md or prompts/agent-team.md for multi). It sits in the user
  message rather than the system prompt because Claude Code's Workflow tool is reserved for
  orchestration the user asks for in their own words.
"""
import json
import tomllib
from pathlib import Path

from pydantic import BaseModel, Field


class UserMessageOptions(BaseModel):
    run_note: str | None = Field(
        default=None, description="Appended to the user message: {cpus} {memory} {gpus} {time}."
    )
    user_prompt_suffix: str | None = Field(
        default=None, description="Text appended to the user message after the run note."
    )
    persistence: bool = Field(
        default=False, description="Append prompts/persistence-<track>.md for the task's track."
    )


def agent_timeout_sec(trial_dir: Path) -> float:
    """The agent budget of this trial, computed as harbor's Trial does."""
    config = json.loads((trial_dir / "config.json").read_text())
    agent = config.get("agent") or {}
    base = agent.get("override_timeout_sec")
    if base is None:
        task_toml = Path(config["task"]["path"]) / "task.toml"
        base = tomllib.loads(task_toml.read_text())["agent"]["timeout_sec"]
    multiplier = config.get("agent_timeout_multiplier")
    if multiplier is None:
        multiplier = config.get("timeout_multiplier")
    if multiplier is None:
        multiplier = 1.0
    return min(base, agent.get("max_timeout_sec") or float("inf")) * multiplier


def _duration(seconds: float) -> str:
    for size, unit in ((3600, "hour"), (60, "minute"), (1, "second")):
        if seconds >= size and seconds % size == 0:
            count = int(seconds // size)
            return f"{count} {unit}{'' if count == 1 else 's'}"
    raise ValueError(f"agent budget of {seconds} s is not a whole number of seconds")


def render_run_note(template: str, environment, trial_dir: Path) -> str:
    env = environment.task_env_config
    if not env.cpus or not env.memory_mb:
        raise ValueError("run_note needs the environment's cpus and memory_mb")
    memory = f"{env.memory_mb // 1024} GiB" if env.memory_mb % 1024 == 0 else f"{env.memory_mb} MiB"
    gpus = f"{env.gpus} GPU{'' if env.gpus == 1 else 's'}" if env.gpus else "no GPU"
    return template.format(cpus=env.cpus, memory=memory, gpus=gpus,
                           time=_duration(agent_timeout_sec(trial_dir)))


def persistence_note(trial_dir: Path) -> str:
    """prompts/persistence-<track>.md for this task's track, the same text for both arms."""
    config = json.loads((trial_dir / "config.json").read_text())
    task_toml = Path(config["task"]["path"]) / "task.toml"
    track = tomllib.loads(task_toml.read_text())["metadata"]["track"]
    note = Path(__file__).resolve().parents[1] / "prompts" / f"persistence-{track}.md"
    if not note.is_file():
        raise ValueError(f"no persistence note for track {track!r}")
    return note.read_text().strip()


def compose(instruction: str, options, environment, trial_dir: Path) -> str:
    parts = [instruction.rstrip()]
    if options.run_note:
        parts.append(render_run_note(options.run_note, environment, trial_dir))
    if options.persistence:
        parts.append(persistence_note(trial_dir))
    if options.user_prompt_suffix:
        parts.append(options.user_prompt_suffix)
    return "\n\n".join(parts) if len(parts) > 1 else instruction
