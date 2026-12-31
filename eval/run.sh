#!/usr/bin/env bash
# Launch one MA-Bench arm through harbor. Everything below is plain `harbor run`: datasets,
# filtering (-i/-x), attempts (-k), concurrency (-n), jobs dir (-o), retries and results are
# harbor's own. This script only maps an arm name to agent flags.
#
#   eval/run.sh <oracle|single|multi> [options] [-- extra harbor run args]
#
# Options (agent arms only):
#   --backend docker|kubernetes  environment profile (default docker; applies to oracle too).
#                         Formal single/multi runs use kubernetes: there the agent container reaches
#                         only the model API. Docker containers have internet access, so agent
#                         arms on docker are refused unless --local-docker is given (debugging only).
#   --job-config FILE     override the selected profile, e.g. a local Kubernetes config
#   -m MODEL              model name (required for single/multi)
#   --cc-version V        Claude Code CLI version (default 2.1.310). Installed offline from
#                         the host cache filled by eval/fetch_cc.sh (agents/claude_code_offline.py);
#                         falls back to harbor's network install if that version is not cached.
#   --online-install      use harbor's stock claude-code agent (network install) instead
#   --sse-shim            relay the model endpoint through eval/sse_shim.py (on the Docker bridge),
#                         for Anthropic-compatible gateways whose streams Claude Code rejects
#   --hint on|off         on appends the arm's prompt file to the user message; off adds nothing.
#                         instruction.md itself is never changed. Default: on for both arms.
#   --hint-at user|system where the hint goes: user (default) appends it to the user message, after
#                         the run note (user_prompt_suffix; offline agents only); system appends it
#                         to the system prompt (append_system_prompt). Claude Code reserves its
#                         Workflow tool for orchestration the user asks for.
#   --hint-file NAME      which file of eval/prompts/ is the hint. Defaults: single ->
#                         discipline.md, multi -> multi-agent-v4.md (the lead-agent prompt: at
#                         least five direct subagents early, validated-submission discipline;
#                         agent-team.md is its agent-teams variant). The arm prompts name the
#                         harness and its tools through {harness} {spawn_tool} {name_field}
#                         {message_tool}, filled from --agent (Claude Code: Agent tool / name /
#                         SendMessage; Codex: spawn_agent / task_name / send_message).
#                         discipline.md is v4 without the three delegation paragraphs, so the
#                         single arm gets the same generic discipline and the arms differ only
#                         in delegation. The text is recorded in the job config.
#   --run-note on|off     on appends the `## Run` section (eval/prompts/run.md) to the user
#                         message of BOTH arms, after the instruction: this trial's CPUs, memory,
#                         GPUs and agent time budget (filled per trial by agents/user_message.py)
#                         and network access (prompts/network-<backend>.md). Default on.
#   --web on|off         off removes Claude Code's web tools (WebSearch, WebFetch) in both arms.
#                         WebSearch runs on the model provider's side, so the network policy
#                         cannot stop it; the run note says there is no internet. Sets
#                         MA_BENCH_WEB_TOOLS so compare_arms.py refuses arms that differ. Default off.
#   --persist on|off      on appends prompts/persistence-<track>.md to the user message of BOTH
#                         arms, after the run note: Research tasks are told to keep searching for a
#                         better result for the whole time, Engineering tasks to keep widening what
#                         the implementation covers instead of stopping at the first working
#                         version. The track comes from the task's [metadata] track, so both arms
#                         always get the same text. Default on. Offline agents only.
#   --subagents on|off    off removes every tool that starts or talks to other agents
#                         (disallowed_tools=Agent,Task,Workflow,SendMessage,ListAgents), so the
#                         agent works alone. Default: single -> off, multi -> on.
#   multi arm             also sets CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0: without it, --print mode
#                         stops background subagents 10 min after the main agent's last turn.
#   --teams on|off        sets CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1/0 in the agent container.
#                         Default: unset.
#   --max-output N|off    CLAUDE_CODE_MAX_OUTPUT_TOKENS in the agent container (per-response
#                         output cap, thinking included). Claude Code falls back to 32000 for
#                         model names it does not know. Default 128000 (its upper bound).
#   --context N|off       CLAUDE_CODE_MAX_CONTEXT_TOKENS: the context window Claude Code assumes
#                         (and auto-compacts within) for non-Claude model names; ignored for
#                         Claude models, which use their own window. Default 1000000.
#   --agent-time S|task   agent working time of every trial in seconds (default 14400: 4 h for every
#                         task, whatever its task.toml says); task keeps each task's own
#                         [agent] timeout_sec. harbor run has no flag for it, so a fixed time goes
#                         into a copy of the job config (agents[0].override_timeout_sec, with the
#                         agent and model) under $MA_BENCH_SCRATCH; --ak/--ae merge into that agent.
#   --cmd-mem-limit G|off every shell command the agent runs gets a per-process address-space
#                         limit of G GiB (ulimit -v via CLAUDE_CODE_SHELL_PREFIX and the wrapper
#                         agents/claude_code_offline.py installs), so one runaway program fails
#                         alone instead of hitting the container limit. Offline agent only.
#                         Default 24 (tasks run in 32 GiB containers; the same for every arm).
#   --codex-multi M       Codex only: which multi-agent tools the agent gets. Harbor persists
#                         this native config inline in each trial's config.json:
#                           off  agents.enabled=false -> Codex declares no multi-agent tool
#                           v2   the default -> the `collaboration` namespace: spawn_agent,
#                                send_message, list_agents, followup_task, interrupt_agent,
#                                wait_agent, so workers also message each other
#                           v1   features.multi_agent=true with v2 off -> `multi_agent_v1`:
#                                spawn_agent, send_input, wait_agent, close_agent, resume_agent,
#                                i.e. lead<->worker only. ONLY up to codex 0.151.0 (see below);
#                                rejected for later versions instead of silently running v2.
#                         Default: single -> off, multi -> v2.
#                         Measured by capturing the tools Codex declares against a local endpoint
#                         (no model calls), with a model the Codex catalog does not know:
#                           0.151.0  features.multi_agent=false removes them; =true gives v1
#                           0.162.1, 0.167.0  features.multi_agent/multi_agent_v2 have NO effect
#                             (always v2; openai/codex#50880: models whose catalog entry sets
#                             multi_agent_version=v2, including the fallback metadata of an
#                             unknown model, force v2). agents.enabled=false does remove them.
#                         Recheck both when --codex-version changes.
#   --agent claude|codex  agent harness (default claude). codex is harbor's Codex CLI agent,
#                         installed offline from $MA_BENCH_CODEX_CACHE (agents/codex_offline.py,
#                         filled by eval/fetch_codex.sh); it reads OPENAI_API_KEY/OPENAI_BASE_URL.
#                         --subagents and --teams are Claude Code options and are rejected with
#                         codex; use --codex-multi instead. --hint works for both harnesses.
#   --codex-version V     Codex CLI version (default 0.167.0)
#   --reasoning-effort E  thinking effort, the same for both arms. Claude Code: CLAUDE_CODE_EFFORT_LEVEL
#                         (low|medium|high|xhigh|max; default max -- unset, 2.1.308 leaves the depth to
#                         the session default and two arms differed ~14x in thinking on one task).
#                         Codex: model_reasoning_effort (default xhigh; Codex sends the value as
#                         reasoning.effort without checking it against the model).
#
# Examples (from the repository root):
#   eval/run.sh oracle -- -i 'E1-*' -i 'R1-*'
#   eval/run.sh multi  -m <model> --backend kubernetes --cc-version 2.1.310 --teams on -- -k 3 -o jobs/multi
#   eval/run.sh single -m <model> --backend kubernetes --cc-version 2.1.310 --teams off -- -k 3 -o jobs/single
# Model endpoint: harbor's claude-code reads ANTHROPIC_BASE_URL and ANTHROPIC_AUTH_TOKEN (or
# ANTHROPIC_API_KEY) from the host environment; with a base URL set, every model tier maps to -m.
# e.g. an Anthropic-compatible gateway:  ANTHROPIC_BASE_URL=<url> ANTHROPIC_AUTH_TOKEN=<key> run.sh ...
# Aggregate with the audit policy applied:
#   python3 eval/aggregate_results.py jobs/multi
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
# Injected prompt parts (eval/prompts/README.md); each can be overridden by the variable.
PROMPTS="$ROOT/eval/prompts"
RUN_NOTE=${RUN_NOTE:-$(cat "$PROMPTS/run.md")}
WEB=off RUN_NOTE_ON=on PERSIST=on
WEB_TOOLS=WebSearch,WebFetch
ARM=${1:?usage: run.sh <oracle|single|multi> [options] [-- harbor args]}; shift
SHIM= MODEL= CC=2.1.310 HINT= HINT_AT=user HINT_FILE= SUB= TEAMS= AGENT=claude_code_offline:ClaudeCodeOffline
HARNESS=claude CODEX=0.167.0 EFFORT= CODEXMULTI=
MAXOUT=128000 CONTEXT=1000000 CMDMEM=24 AGENT_TIME=14400
BACKEND=docker JOB_CONFIG= LOCAL_DOCKER=
# Tools that start or message other agents in Claude Code 2.1.29x-2.1.310 (2.1.308 adds only
# ToolSearch, which cannot load removed tools); --subagents off removes all of them. In 2.1.305 and
# 2.1.310, --teams on adds no tool: it adds name/team_name/mode to Agent, and a named spawn is a
# teammate (no task-list tools in --print mode).
SOLO_DISALLOWED=Agent,Task,Workflow,SendMessage,ListAgents
while [ $# -gt 0 ]; do
  case "$1" in
    --backend) BACKEND=$2; shift 2 ;;
    --local-docker) LOCAL_DOCKER=1; shift ;;
    --job-config) JOB_CONFIG=$2; shift 2 ;;
    -m) MODEL=$2; shift 2 ;;
    --cc-version) CC=$2; shift 2 ;;
    --online-install) AGENT=claude-code; shift ;;
    --sse-shim) SHIM=1; shift ;;
    --hint) HINT=$2; shift 2 ;;
    --hint-at) HINT_AT=$2; shift 2 ;;
    --hint-file) HINT_FILE=$2; shift 2 ;;
    --run-note) RUN_NOTE_ON=$2; shift 2 ;;
    --persist) PERSIST=$2; shift 2 ;;
    --web) WEB=$2; shift 2 ;;
    --subagents) SUB=$2; shift 2 ;;
    --teams) TEAMS=$2; shift 2 ;;
    --max-output) MAXOUT=$2; shift 2 ;;
    --context) CONTEXT=$2; shift 2 ;;
    --cmd-mem-limit) CMDMEM=$2; shift 2 ;;
    --agent-time) AGENT_TIME=$2; shift 2 ;;
    --agent) HARNESS=$2; shift 2 ;;
    --codex-version) CODEX=$2; shift 2 ;;
    --codex-multi) CODEXMULTI=$2; shift 2 ;;
    --reasoning-effort) EFFORT=$2; shift 2 ;;
    --) shift; break ;;
    *) echo "unknown option $1 (put harbor args after --)" >&2; exit 2 ;;
  esac
done
case "$BACKEND" in
  docker)
    DEFAULT_CONFIG="$ROOT/eval/job.yaml"
    if [ "$ARM" != oracle ] && [ -z "$LOCAL_DOCKER" ]; then
      echo "single/multi run on --backend kubernetes; docker containers have internet access." >&2
      echo "Add --local-docker to run an agent on docker anyway (debugging, not a formal result)." >&2
      exit 2
    fi ;;
  kubernetes)
    DEFAULT_CONFIG="$ROOT/eval/job.kubernetes.yaml"
    [ -z "$SHIM" ] || { echo "--sse-shim uses the local Docker bridge; configure a cluster-reachable relay instead" >&2; exit 2; }
    [ -n "${MA_BENCH_SCRATCH:-}" ] || { echo "--backend kubernetes requires MA_BENCH_SCRATCH outside the repository" >&2; exit 2; }
    mkdir -p "$MA_BENCH_SCRATCH"
    export TMPDIR="$MA_BENCH_SCRATCH"
    ;;
  *) echo "--backend docker|kubernetes" >&2; exit 2 ;;
esac
JOB_CONFIG=${JOB_CONFIG:-$DEFAULT_CONFIG}
# {network} by backend: formal runs (kubernetes) reach only the model API, docker has internet.
RUN_NOTE=${RUN_NOTE//"{network}"/$(cat "$PROMPTS/network-$BACKEND.md")}
export PYTHONPATH="$ROOT/eval/agents:$ROOT/eval/environments${PYTHONPATH:+:$PYTHONPATH}"
# harbor comes from the pinned uv environment in eval/ (uv.lock) when uv is available.
if command -v uv >/dev/null 2>&1; then
  HARBOR=(uv run --frozen --project "$ROOT/eval" harbor)
  CONFIG_PYTHON=(uv run --frozen --project "$ROOT/eval" python)
else
  HARBOR=(harbor)
  CONFIG_PYTHON=(python3)
fi
"${CONFIG_PYTHON[@]}" "$ROOT/eval/validate_run_config.py" "$JOB_CONFIG"
# MA_BENCH_DATASET points at another task directory (e.g. a runtime copy with adjusted verifier
# resources); default is the repository dataset.
cmd=("${HARBOR[@]}" run -c "$JOB_CONFIG" -p "${MA_BENCH_DATASET:-$ROOT/dataset}")
CONFIG_ARG=$((${#HARBOR[@]} + 2))
# The agent (-a: import path or harbor name) and -m, with the --agent-time budget.
use_agent() {
  case "$AGENT_TIME" in
    task) cmd+=(-a "$1" -m "$MODEL") ;;
    *[!0-9]*|""|0) echo "--agent-time SECONDS|task" >&2; exit 2 ;;
    *)
      local dir=${MA_BENCH_SCRATCH:-${TMPDIR:-/tmp}} cfg
      cfg="$(mktemp -d "$dir/ma-bench-job.XXXXXX")/job.yaml"
      "${CONFIG_PYTHON[@]}" - "$JOB_CONFIG" "$cfg" "$1" "$MODEL" "$AGENT_TIME" <<'EOF'
import sys
import yaml
src, dst, agent, model, seconds = sys.argv[1:]
config = yaml.safe_load(open(src)) or {}
config['agents'] = [{'name': agent, 'model_name': model, 'override_timeout_sec': float(seconds)}]
with open(dst, 'w') as f:
    yaml.safe_dump(config, f, sort_keys=False)
EOF
      cmd[$CONFIG_ARG]=$cfg ;;
  esac
}
case "$ARM" in
  oracle) cmd+=(-a oracle) ;;
  single|multi)
    [ -n "$MODEL" ] || { echo "-m MODEL is required for $ARM" >&2; exit 2; }
    [ -n "$HINT" ] || HINT=on
    [ -n "$HINT_FILE" ] || { [ "$ARM" = single ] && HINT_FILE=discipline.md || HINT_FILE=multi-agent-v4.md; }
    case "$HINT_FILE" in */*|.*|"") echo "--hint-file takes a file name in eval/prompts/" >&2; exit 2 ;; esac
    [ -f "$PROMPTS/$HINT_FILE" ] || { echo "no such hint file: eval/prompts/$HINT_FILE" >&2; exit 2; }
    MULTI_AGENT_HINT=${MULTI_AGENT_HINT:-$(cat "$PROMPTS/$HINT_FILE")}
    # The arm prompts name the harness and its tools through placeholders, so the same file can
    # go to either harness. Claude Code: the Agent tool, its `name` parameter, SendMessage.
    # Codex: spawn_agent, its task_name, send_message (the collaboration namespace).
    if [ "$HARNESS" = codex ]; then
      HARNESS_NAME=Codex SPAWN_TOOL="spawn_agent tool" NAME_FIELD=task_name MESSAGE_TOOL=send_message
    else
      HARNESS_NAME="Claude Code" SPAWN_TOOL="Agent tool" NAME_FIELD=name MESSAGE_TOOL=SendMessage
    fi
    MULTI_AGENT_HINT=${MULTI_AGENT_HINT//"{harness}"/$HARNESS_NAME}
    MULTI_AGENT_HINT=${MULTI_AGENT_HINT//"{spawn_tool}"/$SPAWN_TOOL}
    MULTI_AGENT_HINT=${MULTI_AGENT_HINT//"{name_field}"/$NAME_FIELD}
    MULTI_AGENT_HINT=${MULTI_AGENT_HINT//"{message_tool}"/$MESSAGE_TOOL}
    case "$MULTI_AGENT_HINT" in *"{"*"}"*) echo "unfilled placeholder in $HINT_FILE" >&2; exit 2 ;; esac
    case "$RUN_NOTE_ON" in on) NOTE=$RUN_NOTE ;; off) NOTE= ;; *) echo "--run-note on|off" >&2; exit 2 ;; esac
    case "$PERSIST" in on) PERSIST_ARG=(--ak "persistence=true") ;; off) PERSIST_ARG=() ;; *) echo "--persist on|off" >&2; exit 2 ;; esac
    # Save the effective arm in agent.env alongside the actual tool switches.
    collaboration=multi
    if [ "$TEAMS" = on ] || { [ "$HINT" = on ] && [ "$HINT_FILE" = agent-team.md ]; }; then
      collaboration=team
    fi
    case "$HARNESS" in
      claude) ;;
      codex)
        [ -z "$SUB$TEAMS" ] || { echo "--subagents/--teams are Claude Code options; use --codex-multi" >&2; exit 2; }
        [ "$HINT:$HINT_AT" != on:system ] || { echo "--hint-at system is a Claude Code option; not with --agent codex" >&2; exit 2; }
        [ -n "$CODEXMULTI" ] || { [ "$ARM" = multi ] && CODEXMULTI=v2 || CODEXMULTI=off; }
        case "$CODEXMULTI" in
          off) CODEX_CFG='{"agents":{"enabled":false}}' ;;
          v2) CODEX_CFG='{"features":{"multi_agent_v2":true}}' ;;
          v1) case "$CODEX" in
                0.1[0-4]*|0.15[01]*) ;;
                *) echo "--codex-multi v1 has no effect on codex $CODEX (always v2, openai/codex#50880); use --codex-version 0.151.0" >&2; exit 2 ;;
              esac
              CODEX_CFG='{"features":{"multi_agent":true,"multi_agent_v2":false}}' ;;
          *) echo "--codex-multi off|v1|v2" >&2; exit 2 ;;
        esac
        [ "$CODEXMULTI" != off ] || collaboration=single
        cmd+=(--ae "MA_BENCH_ARM=$collaboration")
        use_agent codex_offline:CodexOffline
        cmd+=(--ak "version=$CODEX" --ak "config=$CODEX_CFG")
        cmd+=(--ak "reasoning_effort=${EFFORT:-xhigh}")
        [ "$HINT" = on ] && cmd+=(--ak "user_prompt_suffix=$MULTI_AGENT_HINT")
        [ -n "$NOTE" ] && cmd+=(--ak "run_note=$NOTE")
        cmd+=(${PERSIST_ARG[@]+"${PERSIST_ARG[@]}"} "$@")
        echo "+ ${cmd[*]}" >&2; exec "${cmd[@]}" ;;
      *) echo "--agent claude|codex" >&2; exit 2 ;;
    esac
    use_agent "$AGENT"; cmd+=(--ak "reasoning_effort=${EFFORT:-max}")
    [ -n "$NOTE" ] && cmd+=(--ak "run_note=$NOTE")
    cmd+=(${PERSIST_ARG[@]+"${PERSIST_ARG[@]}"})
    case "$HINT:$HINT_AT" in
      on:system) cmd+=(--ak "append_system_prompt=$MULTI_AGENT_HINT") ;;
      on:user) cmd+=(--ak "user_prompt_suffix=$MULTI_AGENT_HINT") ;;
      off:user|off:system) ;; *) echo "--hint on|off, --hint-at user|system" >&2; exit 2 ;;
    esac
    # Run note, persistence, user-message hint and cmd-mem-limit exist in the offline agent only.
    if [ "$AGENT" = claude-code ] && { [ -n "$NOTE" ] || [ "$PERSIST" = on ] || [ "$HINT:$HINT_AT" = on:user ] || [ "$CMDMEM" != off ]; }; then
      echo "--online-install: add --run-note off --persist off --hint-at system --cmd-mem-limit off" >&2; exit 2
    fi
    [ -n "$CC" ] && cmd+=(--ak "version=$CC")
    [ -n "$SUB" ] || { [ "$ARM" = single ] && SUB=off || SUB=on; }
    case "$SUB" in on) DISALLOWED= ;; off) DISALLOWED=$SOLO_DISALLOWED ;; *) echo "--subagents on|off" >&2; exit 2 ;; esac
    case "$WEB" in on) ;; off) DISALLOWED=${DISALLOWED:+$DISALLOWED,}$WEB_TOOLS ;; *) echo "--web on|off" >&2; exit 2 ;; esac
    [ "$SUB" != off ] || collaboration=single
    cmd+=(--ae "MA_BENCH_WEB_TOOLS=$WEB" --ae "MA_BENCH_ARM=$collaboration")
    [ -n "$DISALLOWED" ] && cmd+=(--ak "disallowed_tools=$DISALLOWED")
    # Multi arm only: in --print mode Claude Code stops background subagents 10 min after the
    # main agent's last turn (CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS, default 600000); 0 waits for them.
    [ "$ARM" = multi ] && cmd+=(--ae "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0")
    case "$TEAMS" in "") ;; on) cmd+=(--ae "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1") ;;
      off) cmd+=(--ae "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=0") ;; *) echo "--teams on|off" >&2; exit 2 ;; esac
    case "$MAXOUT" in off) ;; *[!0-9]*|"") echo "--max-output N|off" >&2; exit 2 ;; *) cmd+=(--ae "CLAUDE_CODE_MAX_OUTPUT_TOKENS=$MAXOUT") ;; esac
    case "$CONTEXT" in off) ;; *[!0-9]*|"") echo "--context N|off" >&2; exit 2 ;; *) cmd+=(--ae "CLAUDE_CODE_MAX_CONTEXT_TOKENS=$CONTEXT") ;; esac
    case "$CMDMEM" in off) ;; *[!0-9]*|"") echo "--cmd-mem-limit G|off" >&2; exit 2 ;;
      *) cmd+=(--ae "CLAUDE_CODE_SHELL_PREFIX=/usr/local/bin/ma-bench-memlimit" --ae "MA_BENCH_CMD_MEM_LIMIT_KB=$((CMDMEM * 1024 * 1024))") ;; esac ;;
  *) echo "arm must be oracle, single or multi" >&2; exit 2 ;;
esac
cmd+=("$@")
if [ -n "$SHIM" ]; then
  [ -n "${ANTHROPIC_BASE_URL:-}" ] || { echo "--sse-shim needs ANTHROPIC_BASE_URL" >&2; exit 2; }
  BRIDGE=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
  SHIM_PORT=${SSE_SHIM_PORT:-18765}
  python3 "$ROOT/eval/sse_shim.py" "$ANTHROPIC_BASE_URL" --bind "$BRIDGE" --port "$SHIM_PORT" &
  SHIM_PID=$!; trap 'kill $SHIM_PID 2>/dev/null || true' EXIT; sleep 1
  export ANTHROPIC_BASE_URL="http://$BRIDGE:$SHIM_PORT"
fi
echo "+ ${cmd[*]}" >&2
"${cmd[@]}"
