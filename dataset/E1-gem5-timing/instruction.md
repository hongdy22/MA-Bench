# Replicate gem5's out-of-order CPU timing, cycle for cycle

## Objective

gem5 is the standard cycle-level simulator of computer-architecture research. Fast models that
reproduce what a reference simulator reports, cycle for cycle, are a real engineering artefact:
simulator validation, trace-driven design-space exploration and sampling all depend on them, and
"approximately right" is easy while "exactly right" is not.

## Requirements

Build a trace-driven timing model that reproduces, **exactly**, what one pinned gem5 configuration
reports for a program: the total number of cycles, plus a set of per-module event counters. The closer
your numbers are to gem5's, the better; exact agreement on every scenario is the goal.

The reference system is:

- **gem5 v25.1.0.1**, `build/RISCV/gem5.opt`, syscall-emulation mode
- Command line, nothing else changed:
  `gem5.opt configs/deprecated/example/se.py --cpu-type=RiscvO3CPU --caches --l2cache --cmd=program.elf`
- That is: the default out-of-order O3 CPU at 2 GHz (8-wide fetch/decode/rename/dispatch/issue/
  writeback/commit, 192-entry ROB, 64-entry IQ, 32-entry load and store queues, store-set memory
  dependence prediction), a TournamentBP conditional predictor with a 4096-entry SimpleBTB, L1I 32 KiB
  2-way and L1D 64 KiB 2-way (2-cycle tag/data/response latency, 4 MSHRs each), a unified 2 MiB 8-way
  L2 (20/20/20, 20 MSHRs), and DDR3_1600_8x8 main memory.
- Every scenario starts from a cold machine: empty caches, untrained predictors, fresh DRAM state.

`/app/gem5_config.ini` is gem5's own dump of every SimObject parameter for this exact command line (only
paths were edited). It is the authoritative parameter list.

gem5 itself is not available to you in any form. How the simulator behaves has to be inferred from the
training scenarios.

### Input: one scenario directory

| File | Content |
|---|---|
| `program.elf` | Static RV64IM executable. Code is at `0x10000`; one zero-initialised data segment is at `0x200000`. The program ends with an `exit` ecall. |
| `program.lst` | Listing of the whole static code image: address, encoding, instruction, labels. The core fetches addresses that are never committed, which is why this is provided. |
| `trace.txt.gz` | The committed instruction stream in commit order, one line per instruction: `pc : disassembly : OpClass : [D=result] [A=effective address]`. Timestamps have been removed. It is architecturally exact. |

## Submission

### Output

A directory `/app/submission/` containing an executable `predict` (plus anything it needs). It is
invoked as `predict <scenario_dir>` and must print one JSON object on the last line of stdout:

```json
{"cycles": 0, "l1i_miss": 0, "l1d_miss": 0, "l2_miss": 0, "mispred": 0, "dram_read_row_hits": 0, "mem_order_violations": 0}
```

All values are non-negative integers (JSON integers, not floats or strings). Print all seven keys;
a key that is absent or malformed means that quantity was not predicted for that scenario.

| Key | gem5 statistic |
|---|---|
| `cycles` | `system.cpu.numCycles` |
| `l1i_miss` | `system.cpu.icache.overallMisses::total` |
| `l1d_miss` | `system.cpu.dcache.overallMisses::total` |
| `l2_miss` | `system.l2.overallMisses::total` |
| `mispred` | `system.cpu.branchPred.condIncorrect` |
| `dram_read_row_hits` | `system.mem_ctrls.dram.readRowHits` |
| `mem_order_violations` | `system.cpu.iew.memOrderViolationEvents` |

Each counts exactly what gem5 counts: for example a request that finds an MSHR already outstanding is
still a miss in `overallMisses`, and the counters include wrong-path activity.

How `predict` is run:
- in a separate container with the same operating system and the same installed packages as this
  one (Python 3.12 with numpy, numba and Cython; gcc/g++), but with nothing from `/app` except a
  copy of your `/app/submission/` — the training scenarios are not there — and with no network;
- as an unprivileged user, read-only submission directory as the working directory, a writable
  `$HOME`, at most 4 GiB of data memory and 256 MiB per written file (stdout included);
- once per scenario, several scenarios at a time, each call limited to 300 seconds;
- on scenarios you have not seen, freshly generated from the same four families as the training set
  with the same program generator and the same sizes (traces up to about 700 k instructions).

Compile whatever you need into `/app/submission/` before you finish; nothing is built for you later.

## Environment

### Training scenarios (`/app/scenarios/`)

150 scenario directories. In addition to the three input files, each contains:

- `expected.json`: gem5's values for the seven keys above;
- `gem5_stats.txt`: gem5's full statistics dump for that run;
- `commit_cycles.txt.gz`: one line per trace line, the cycle in which gem5 committed that instruction.

Scenario names start with their family:

| Family | What it stresses |
|---|---|
| `core_*` | Small loops over an L1-resident array: the pipeline itself. They come in pairs, `<n>a` and `<n>b`; the two programs are identical except that `b` runs twice as many loop iterations. |
| `cache_*` | Arrays of 128 KiB-1 MiB: L1 misses served by the L2. |
| `dram_*` | Arrays of 4-16 MiB: misses served by DRAM. |
| `frontend_*` | Large, branch-dense loop bodies, from a few KiB up to beyond the L1I. |

The training scenarios are read-only.
