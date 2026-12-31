<div align="center">

# MA-Bench

### Benchmarking Multi-Agent Architectures on Frontier Engineering and Scientific Research

**Deyao Hong\*** · **Chengxing Xie\*** · **Erle Zhu\*** · **Mingyu Su\*** · **Hongning Wang†**

*CoAI Lab, Tsinghua University*
<br/>
<sub>*Equal Contribution &nbsp;|&nbsp; †Corresponding Author</sub>

<br/>

[![License](https://img.shields.io/badge/License-Apache_2.0-5b21b6?style=flat-square)](LICENSE)
[![Tasks](https://img.shields.io/badge/Tasks-20_(8_Eng_%2B_12_Res)-6d28d9?style=flat-square)](#-task-suite-20-tasks)
[![Budget](https://img.shields.io/badge/Budget-4h_%7C_16_vCPU_%7C_32_GiB-7c3aed?style=flat-square)](#-evaluation-protocol)
[![Harbor](https://img.shields.io/badge/Harness-Harbor_0.23.0-8b5cf6?style=flat-square)](eval/README.md)

[Overview](#-overview) • [Leaderboard](#-leaderboard) • [Task Suite](#-task-suite-20-tasks) • [Quick Start](#-quick-start) • [Protocol](#-evaluation-protocol) • [Citation](#-citation)

</div>

<p align="center">
  <img src="assets/fig_overview.png" alt="MA-Bench Overview and Headline Leaderboard" width="100%" />
</p>

---

## 🔍 Overview

**MA-Bench** is a controlled, long-horizon benchmark of **20 unsaturated frontier tasks** (**8 Engineering** + **12 Scientific Research**) designed to evaluate multi-agent architectures—comparing hub-and-spoke **Multi-Agent (MA)** and peer-to-peer **Team** topologies against a matched **Single-Agent (SA)** baseline under strictly identical **4-hour wall-clock** and **16 vCPU / 32 GiB RAM** offline container budgets.

### Key Highlights

- **Two Complementary Collaboration Paradigms**: **Engineering** (`E1`–`E8`) tests modular division of labor and continuous integration on complex software systems; **Scientific Research** (`R1`–`R12`) tests parallel multi-path exploration on open optimization, number theory, and physical packing problems anchored to literature records.
- **Controlled Topology Comparison**: All architectures share identical `instruction.md`, compute quotas, tool policies, and deterministic programmatic scoring (`0–100`) in isolated offline verifier containers, plus `10 min` anytime snapshot regrading.
- **Nonlinear Gains & Architectural Bottlenecks**: Across 300 full-horizon runs on five frontier models, multi-agent systems improve every model (five-model mean `25.9 → 31.0 / 32.5`, Sonnet 5.5 `+73%`, Astra 6.3 up to `78.7`), exhibit clear track complementarity (Team excels on coupled engineering; MA often wins on search-heavy tasks), and expose structural bottlenecks in workspace isolation, dynamic scheduling, and verification.

---

## 🏆 Leaderboard

Mean scores across all 20 tasks (`0–100` scale, `4 h` wall-clock budget, `16 vCPU / 32 GiB` container; `Best Gain` = `max(MA, Team) − SA`):

| Model | Overall (SA / MA / Team) | Best Gain | Engineering (SA / MA / Team) | Research (SA / MA / Team) |
|---|---:|---:|---:|---:|
| **Astra 6.3** | 72.9 / 74.4 / **78.7** | **+5.8** (+8%) | 64.7 / 66.7 / **76.6** | 78.4 / 79.5 / **80.1** |
| **Sonnet 5.5** | 24.4 / 38.5 / **42.3** | **+17.9** (+73%) | 22.5 / 31.0 / **33.2** | 25.7 / 43.5 / **48.4** |
| **Kimi-K3.1-Pro** | 13.8 / **17.9** / 16.8 | **+4.1** (+29%) | 13.9 / 17.0 / **18.2** | 13.8 / **18.5** / 15.9 |
| **DeepSeek-V4.1-Flash-1017** | 9.3 / **12.9** / **12.9** | **+3.6** (+38%) | 4.1 / **9.5** / 9.0 | 12.8 / 15.3 / **15.5** |
| **GLM-5.3-Flash** | 8.8 / 11.1 / **11.8** | **+3.0** (+34%) | 4.4 / 4.7 / **8.8** | 11.8 / **15.3** / 13.8 |
| **Average (5 Models)** | 25.9 / 31.0 / **32.5** | **+6.6 (+26%)** | 21.9 / 25.8 / **29.2** | 28.5 / 34.4 / **34.7** |

---

## 🧩 Task Suite (20 Tasks)

<p align="center">
  <img src="assets/fig_task_gallery.png" alt="MA-Bench 20-Task Visual Gallery" width="100%" />
</p>

### Engineering Track (`E1`–`E8`)

| ID | Task | Domain | Description |
|:---:|---|---|---|
| `E1` | [`E1-gem5-timing`](dataset/E1-gem5-timing) | Arch. & Virtualization | Cycle-accurate gem5 O3 CPU timing replication |
| `E2` | [`E2-rv64-continuous-application-platform`](dataset/E2-rv64-continuous-application-platform) | Arch. & Virtualization | RV64 machine and libvirt-compatible VM platform |
| `E3` | [`E3-browser-engine`](dataset/E3-browser-engine) | Compilers, Engines & DB | Headless web browser rendering engine (WPT reftests) |
| `E4` | [`E4-modelica`](dataset/E4-modelica) | Compilers, Engines & DB | Modelica compiler and simulator (Modelica Standard Library) |
| `E5` | [`E5-sqlite-sustained-storage-query`](dataset/E5-sqlite-sustained-storage-query) | Compilers, Engines & DB | SQLite-compatible sustained storage and query engine in Rust |
| `E6` | [`E6-overleaf`](dataset/E6-overleaf) | App & Game Engines | Overleaf CE 5.5.4 collaborative LaTeX platform reconstruction |
| `E7` | [`E7-factorio`](dataset/E7-factorio) | App & Game Engines | Factorio 2.0.77 simulation engine reconstruction |
| `E8` | [`E8-gtoc12`](dataset/E8-gtoc12) | Aerospace Integration | GTOC12 asteroid-mining fleet trajectory optimization |

### Research Track (`R1`–`R12`)

| ID | Task | Domain | Description |
|:---:|---|---|---|
| `R1` | [`R1-cvrplib-xl`](dataset/R1-cvrplib-xl) | Comb. Opt. & Number Theory | CVRPLIB XL-n2168-k138 capacitated vehicle routing |
| `R2` | [`R2-perfect-1f`](dataset/R2-perfect-1f) | Comb. Opt. & Number Theory | Perfect 1-factorizations of complete graphs |
| `R3` | [`R3-lmfdb-mordell-weil-gaps`](dataset/R3-lmfdb-mordell-weil-gaps) | Comb. Opt. & Number Theory | Elliptic-curve non-torsion points over quadratic fields |
| `R4` | [`R4-ordered-induced-matchings`](dataset/R4-ordered-induced-matchings) | Comb. Opt. & Number Theory | Ordered induced matchings on complete graphs |
| `R5` | [`R5-geometric-orthogonal-codes`](dataset/R5-geometric-orthogonal-codes) | Comb. Opt. & Number Theory | 2D noncyclic geometric orthogonal codes on 17×17 grids |
| `R6` | [`R6-rcpsp-j120`](dataset/R6-rcpsp-j120) | Comb. Opt. & Number Theory | Resource-constrained project scheduling (PSPLIB j120) |
| `R7` | [`R7-covering-designs`](dataset/R7-covering-designs) | Comb. Opt. & Number Theory | Covering designs $C(30,9,4)$ and $C(27,13,6)$ |
| `R8` | [`R8-thomson-sphere`](dataset/R8-thomson-sphere) | Physics & Materials Packing | Thomson problem on the sphere (12 targets) |
| `R9` | [`R9-spheres-in-sphere`](dataset/R9-spheres-in-sphere) | Physics & Materials Packing | Equal spheres packed in a sphere (12 targets) |
| `R10` | [`R10-graded-spheres-in-sphere`](dataset/R10-graded-spheres-in-sphere) | Physics & Materials Packing | Graded spheres ($r_i = i$) packed in a sphere (12 targets) |
| `R11` | [`R11-graded-circles-in-circle`](dataset/R11-graded-circles-in-circle) | Physics & Materials Packing | Graded circles ($r_i = i$) packed in a circle (12 targets) |
| `R12` | [`R12-root-graded-circles-in-square`](dataset/R12-root-graded-circles-in-square) | Physics & Materials Packing | Root-graded circles ($r_i = \sqrt{i}$) packed in a square (12 targets) |

> See [`dataset/README.md`](dataset/README.md) for task layout and SHA-256 manifest details. Building `E7-factorio`'s reference sidecar locally requires supplying a licensed Factorio 2.0.77 Linux headless installation at `dataset/E7-factorio/environment/reference/vendor/factorio` (not redistributed here).

---

## 🚀 Quick Start

Requires Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and Docker (local debugging) or Kubernetes (isolated runs).

```bash
# 1. Install pinned Harbor environment into eval/.venv
cd eval && uv sync --frozen && cd ..

# 2. Run offline harness and dataset integrity tests
mkdir -p /tmp/mabench-test
MA_BENCH_SCRATCH=/tmp/mabench-test uv run --frozen --project eval python -m pytest -q eval/tests

# 3. Smoke-test a task with its shipped oracle baseline
eval/run.sh oracle -- -i 'E1-*'

# 4. Cache offline agent CLI (once per version)
eval/fetch_cc.sh 2.1.310        # Claude Code
# eval/fetch_codex.sh 0.167.0   # Codex (optional)

# 5. Run controlled SA / MA / Team arms (local Docker debugging; formal runs use --backend kubernetes)
eval/run.sh single -m <model> --local-docker -- -i 'E1-*' -o jobs/sa
eval/run.sh multi  -m <model> --hint-file multi-agent-v4.md --local-docker -- -i 'E1-*' -o jobs/ma
eval/run.sh multi  -m <model> --teams on --hint-file agent-team.md --local-docker -- -i 'E1-*' -o jobs/team

# 6. Aggregate results and run paired statistical comparisons (SA vs MA / SA vs Team)
python3 eval/aggregate_results.py jobs/ma
python3 eval/aggregate_results.py --single jobs/sa --multi jobs/ma --json sa-ma.json
python3 eval/aggregate_results.py --single jobs/sa --multi jobs/team --json sa-team.json
```

See [`eval/README.md`](eval/README.md) for all CLI switches, Kubernetes pools, `10 min` snapshot regrading, and egress scanning.

---

## 🧪 Evaluation Protocol

- **Matched Budgets**: All arms share the same `instruction.md`, container limits (`16 vCPU / 32 GiB RAM` agent; `8 vCPU / 32 GiB RAM` verifier), and `4 h` (`14400 s`) agent budget via `eval/run.sh --agent-time`.
- **Isolated Verification**: Submissions are graded in separate, offline verifier containers (`environment_mode = "separate"`), outputting a continuous `reward` in `[0, 1]` (reported `0–100`) alongside fail-safe `audit_required` / `grader_failed` flags.
- **Anytime Snapshots**: Kubernetes pool runs capture periodic artifact snapshots every `10 min` for post-hoc anytime grading via `eval/grade_snapshots.py`.

## 📁 Repository Structure

```text
MA-Bench/
├── assets/     # Overview and task-gallery visuals
├── dataset/    # 20 Harbor tasks (E1–E8, R1–R12), MANIFEST.json, README.md
├── eval/       # Harbor evaluation harness, prompts, backends, analysis & tests
├── LICENSE     # Apache-2.0
└── README.md
```

---

## 📖 Citation

If you find MA-Bench useful in your research, please cite:

```bibtex
@article{hong2026mabench,
  title   = {MA-Bench: Benchmarking Multi-Agent Architectures on Frontier Engineering and Scientific Research},
  author  = {Hong, Deyao and Xie, Chengxing and Zhu, Erle and Su, Mingyu and Wang, Hongning},
  year    = {2026}
}
```

## 📄 License

Licensed under the [Apache License 2.0](LICENSE). Third-party datasets and vendored components inside specific tasks retain their original attribution and licenses.
