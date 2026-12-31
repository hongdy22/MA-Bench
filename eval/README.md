# MA-Bench Evaluation Harness

Harbor launcher, offline agent adapters, Kubernetes backend, and analysis tools for [`../dataset/`](../dataset/). Everything underneath is standard `harbor run` (pinned to `harbor 0.23.0` in `uv.lock`).

## Components

| File | Purpose |
|---|---|
| `run.sh` | Maps arm name (`oracle`, `single`, `multi`) and switches to `harbor run` flags |
| `job.yaml`, `job.kubernetes.yaml`, `job.kubernetes-pool.yaml` | Harbor `JobConfig` profiles (Docker, dynamic K8s namespaces, pre-provisioned K8s pools) |
| `agents/claude_code_offline.py`, `agents/codex_offline.py` | Offline Claude Code and Codex CLI adapters |
| `agents/user_message.py` | Composes `instruction.md` with prompt modules from [`prompts/`](prompts/README.md) |
| `environments/kubernetes_native.py` | Unprivileged pod-per-service Kubernetes backend with NetworkPolicies and snapshots |
| `k8s_preflight.py` | Offline Kubernetes manifest validator |
| `fetch_cc.sh`, `fetch_codex.sh` | Checksum-verified local CLI downloaders |
| `prewarm.sh`, `apt_mirror_proxy.py` | Optional local Docker image pre-builder |
| `grade_snapshots.py` | Post-hoc snapshot grader (`points.csv` + content-hash cache) |
| `aggregate_results.py`, `compare_arms.py`, `trial_policy.py`, `reward_contract.py`, `task_identity.py` | Audit-aware aggregation and paired arm statistics |
| `egress_scan.py` | Post-hoc network-access scanner for Claude Code transcripts (`agent/claude-code.txt`) |
| `sse_shim.py` | Local SSE normalization relay (`run.sh --sse-shim`) |

## Quick Start

```bash
# 1. Install pinned environment
cd eval && uv sync --frozen && cd ..

# 2. Run offline unit and dataset integrity tests
mkdir -p /tmp/mabench-test
MA_BENCH_SCRATCH=/tmp/mabench-test uv run --frozen --project eval python -m pytest -q eval/tests

# 3. Cache offline agent CLI (once per version)
eval/fetch_cc.sh 2.1.310
# eval/fetch_codex.sh 0.167.0

# 4. Oracle smoke test
eval/run.sh oracle -- -i 'E1-*'

# 5. Local Docker debugging runs (formal runs use --backend kubernetes)
eval/run.sh single -m <model> --local-docker -- -k 1 -o jobs/single
eval/run.sh multi  -m <model> --hint-file multi-agent-v4.md --local-docker -- -k 1 -o jobs/multi
eval/run.sh multi  -m <model> --teams on --hint-file agent-team.md --local-docker -- -k 1 -o jobs/team

# Codex CLI (single: --codex-multi off; multi: --codex-multi v2 peer collaboration)
eval/run.sh single -m <model> --agent codex --local-docker -- -k 1 -o jobs/codex-sa
eval/run.sh multi  -m <model> --agent codex --hint-file agent-team.md --local-docker -- -k 1 -o jobs/codex-team

# 6. Aggregate and compare
python3 eval/aggregate_results.py jobs/team
python3 eval/aggregate_results.py --single jobs/single --multi jobs/team
```

Credentials are read from the host environment (`ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`/`ANTHROPIC_API_KEY` for Claude Code; `OPENAI_BASE_URL` + `OPENAI_API_KEY` for Codex).

## Arm Switches (`eval/run.sh`)

| Switch | Effect | Default |
|---|---|---|
| `--backend docker\|kubernetes` | Execution backend (`docker` agent runs require `--local-docker`) | `docker` |
| `--job-config FILE` | Override Harbor `JobConfig` YAML | profile default |
| `--agent claude\|codex` | Agent CLI harness | `claude` |
| `--hint on\|off` | Append `--hint-file` prompt module | `on` |
| `--hint-at user\|system` | Prompt placement (`system` is Claude Code only) | `user` |
| `--hint-file NAME` | File under `eval/prompts/` | single: `discipline.md`, multi: `multi-agent-v4.md` |
| `--run-note on\|off` | Append `prompts/run.md` (`{cpus}`, `{memory}`, `{gpus}`, `{time}`, `{network}`) | `on` |
| `--persist on\|off` | Append `prompts/persistence-<track>.md` | `on` |
| `--web on\|off` | Disable `WebSearch,WebFetch` and set `MA_BENCH_WEB_TOOLS` (Claude Code only) | `off` |
| `--subagents on\|off` | Disable `Agent,Task,Workflow,SendMessage,ListAgents` when `off` (Claude Code only) | single: `off`, multi: `on` |
| `--teams on\|off` | Set `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1/0` (Claude Code only) | unset |
| `--codex-multi off\|v2\|v1` | Codex multi-agent mode (`v1` requires `--codex-version <= 0.151.0`) | single: `off`, multi: `v2` |
| `--agent-time S\|task` | Agent working time in seconds (`task` keeps each task's `task.toml` timeout) | `14400` (4 h) |
| `--cmd-mem-limit G\|off` | Per-process `ulimit -v` in GiB via `CLAUDE_CODE_SHELL_PREFIX` (Claude Code offline only) | `24` |
| `--cc-version V` / `--codex-version V` | Pinned offline CLI versions | `2.1.310` / `0.167.0` |
| `--reasoning-effort E` | Thinking effort (`CLAUDE_CODE_EFFORT_LEVEL` / Codex `model_reasoning_effort`) | claude: `max`, codex: `xhigh` |
| `--max-output N\|off` / `--context N\|off` | Output token cap / assumed context window (Claude Code only) | `128000` / `1000000` |
| `--online-install` / `--sse-shim` | Stock Harbor Claude Code install / local SSE relay | `off` |

## Kubernetes Runs & Snapshots

1. Copy `eval/job.kubernetes.yaml` or `eval/job.kubernetes-pool.yaml` outside the repository and fill in cluster settings (`kubeconfig`, `image_manifest`, `pools` / `agent_egress_rules`).
2. Validate manifests offline:
   ```bash
   MA_BENCH_SCRATCH=/tmp/mabench-test uv run --frozen --project eval python eval/k8s_preflight.py --config /path/to/pool.yaml
   ```
3. Run agents with periodic snapshots (`snapshot_interval_sec: 600` in pool config):
   ```bash
   eval/run.sh multi -m <model> --backend kubernetes --job-config /path/to/pool.yaml \
     --hint-file multi-agent-v4.md -- --disable-verification -o jobs/ma
   ```
4. Grade snapshots and final submissions (use `--task-minutes E2= E5= E7=` to grade final-only on multi-hour verifiers):
   ```bash
   python3 eval/grade_snapshots.py jobs/ma --env-config /path/to/pool.yaml --out scores/ma --concurrency 4
   ```

Codex trials store the multi-agent switches inline in `config.json` under
`agent.kwargs.config`. Snapshot grading uses these switches even after moving a trial.
For older runs it reads the original TOML file. If the launcher's temporary file is
missing, it can infer the arm from the recorded `trials_dir` ending in
`jobs/single/<job>` or `jobs/multi/<job>`. Check this inference against any manual
overrides. Unresolved Codex trials have `arm=unknown` in `points.csv`.

## Aggregation, Auditing & Comparison

```bash
# Scan Claude Code transcripts for attempted network access
python3 eval/egress_scan.py jobs/single jobs/multi --csv egress.csv --clean-list candidates.txt

# Paired arm comparison (gain, A12, stratified bootstrap 95% CI, permutation & Bayesian signed-rank tests)
python3 eval/aggregate_results.py --single jobs/single --multi jobs/multi [--cleared cleared.txt] [--json summary.json] [--rope 0.02]
```

- `aggregate_results.py` and `compare_arms.py` exclude infrastructure/grader faults (`grader_failed`, startup/slot failures, `exit 137/143`) into a separate list, hold `audit_required=1` trials out of the main mean until listed in `--cleared`, and refuse mismatched configurations or task identities unless `--allow-mismatch` is passed.

### Trial inclusion

Run SA vs MA and SA vs Team separately. For compatibility, both commands use
`--multi` for the comparison side. The report records its architecture in
`arm_labels.multi`. Pass each job directory once, or use the jobs root supplied to `-o`.

```bash
python3 eval/aggregate_results.py --single jobs/single --multi jobs/multi --json sa-ma.json
python3 eval/aggregate_results.py --single jobs/single --multi jobs/team --json sa-team.json
```

- The launcher saves `MA_BENCH_ARM` in `config.json` under `agent.env`. Snapshots
  and summaries use `single`, `multi`, or `team` for the configured architecture.
  With delegation enabled, the Teams switch or the bundled Team prompt selects Team.
  These labels describe configuration only. They do not establish that agents exchanged messages.
- For older runs, the reader checks the recorded tool settings, Codex switches,
  Teams flag and bundled Team prompt. Missing evidence or contradictory labels
  yield `unknown`. Paired reports reject unknown or misplaced trials. A standalone
  summary with only unknown labels is diagnostic. Mixing arms is always rejected.
- A resolved trial path or Harbor trial UUID can appear only once per report.
  Regrades sharing a source trial UUID count as the same agent run. Choose one
  time point per run when aggregating regrades. For archives without UUIDs,
  paths detect aliases but cannot identify copies moved to independent directories.
  Neither duplicates nor mixed arms can be allowed with `--allow-mismatch`.
- Both summary modes exclude startup failures and external exits 137/143 even
  when a reward was saved. They retain scored agent timeouts and model failures
  under the existing audit policy.
