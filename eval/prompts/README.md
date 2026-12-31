# Injected Prompt Modules

Each agent receives a single user message consisting of the task's fixed `instruction.md` followed by the enabled prompt modules below, separated by blank lines. `eval/run.sh` selects the modules and `eval/agents/user_message.py` fills trial-specific placeholders.

| File | Switch | Arms | Content |
|---|---|---|---|
| `run.md` | `--run-note on` (default) | both | `## Run`: `{cpus}`, `{memory}`, `{gpus}`, `{time}` from the started container and enforced agent budget, plus `{network}` from `network-<backend>.md` |
| `network-<backend>.md` | `--backend` | both | Network policy description inserted at `{network}` |
| `persistence-research.md`, `persistence-engineering.md` | `--persist on` (default) | both | Selected from the task's `[metadata] track`; identical across arms |
| `discipline.md` | `--hint on` (single default) | single | Shared operational discipline without delegation instructions |
| `multi-agent-v4.md` | `--hint on` (multi default) | multi | Hub-and-spoke lead-agent prompt plus the shared discipline of `discipline.md` |
| `agent-team.md` | `--hint-file agent-team.md` (`--teams on`) | multi | Peer-to-peer team variant plus the shared discipline of `discipline.md` |

## Harness-Neutral Placeholders

`multi-agent-v4.md` and `agent-team.md` parameterize harness names and tool identifiers via placeholders populated by `eval/run.sh` according to `--agent`:

| Placeholder | Claude Code | Codex |
|---|---|---|
| `{harness}` | `Claude Code` | `Codex` |
| `{spawn_tool}` | `Agent tool` | `spawn_agent tool` |
| `{name_field}` | `name` | `task_name` |
| `{message_tool}` | `SendMessage` | `send_message` |

Any unfilled placeholder aborts the launch before starting a container.
