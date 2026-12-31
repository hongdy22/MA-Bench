# MA-Bench Dataset

20 Harbor tasks (**8 Engineering**: `E1`–`E8`; **12 Research**: `R1`–`R12`). Agent containers use `16` vCPUs / `32 GiB` RAM; separate offline verifier containers use `8` vCPUs / `32 GiB` RAM. Formal runs enforce a uniform `4 h` (`14400 s`) agent time budget via `eval/run.sh --agent-time`.

## Task Catalog

### Engineering (`E1`–`E8`)

| ID | Directory | Domain | Summary |
|---|---|---|---|
| `E1` | `E1-gem5-timing` | Arch. & Virtualization | Cycle-accurate gem5 O3 CPU timing replication |
| `E2` | `E2-rv64-continuous-application-platform` | Arch. & Virtualization | RV64 machine and libvirt-compatible VM platform |
| `E3` | `E3-browser-engine` | Compilers, Engines & DB | Headless web browser rendering engine (WPT reftests) |
| `E4` | `E4-modelica` | Compilers, Engines & DB | Modelica compiler and simulator (Modelica Standard Library) |
| `E5` | `E5-sqlite-sustained-storage-query` | Compilers, Engines & DB | SQLite-compatible sustained storage and query engine in Rust |
| `E6` | `E6-overleaf` | App & Game Engines | Overleaf CE 5.5.4 collaborative LaTeX platform reconstruction |
| `E7` | `E7-factorio` | App & Game Engines | Factorio 2.0.77 simulation engine reconstruction |
| `E8` | `E8-gtoc12` | Aerospace Integration | GTOC12 asteroid-mining fleet trajectory optimization |

### Research (`R1`–`R12`)

| ID | Directory | Domain | Summary |
|---|---|---|---|
| `R1` | `R1-cvrplib-xl` | Comb. Opt. & Number Theory | CVRPLIB XL-n2168-k138 capacitated vehicle routing |
| `R2` | `R2-perfect-1f` | Comb. Opt. & Number Theory | Perfect 1-factorizations of complete graphs |
| `R3` | `R3-lmfdb-mordell-weil-gaps` | Comb. Opt. & Number Theory | Elliptic-curve non-torsion points over quadratic fields |
| `R4` | `R4-ordered-induced-matchings` | Comb. Opt. & Number Theory | Ordered induced matchings on complete graphs |
| `R5` | `R5-geometric-orthogonal-codes` | Comb. Opt. & Number Theory | 2D noncyclic geometric orthogonal codes on 17×17 grids |
| `R6` | `R6-rcpsp-j120` | Comb. Opt. & Number Theory | Resource-constrained project scheduling (PSPLIB j120) |
| `R7` | `R7-covering-designs` | Comb. Opt. & Number Theory | Covering designs C(30,9,4) and C(27,13,6) |
| `R8` | `R8-thomson-sphere` | Physics & Materials Packing | Thomson problem on the sphere (12 targets) |
| `R9` | `R9-spheres-in-sphere` | Physics & Materials Packing | Equal spheres packed in a sphere (12 targets) |
| `R10` | `R10-graded-spheres-in-sphere` | Physics & Materials Packing | Graded spheres (r_i = i) packed in a sphere (12 targets) |
| `R11` | `R11-graded-circles-in-circle` | Physics & Materials Packing | Graded circles (r_i = i) packed in a circle (12 targets) |
| `R12` | `R12-root-graded-circles-in-square` | Physics & Materials Packing | Root-graded circles (r_i = sqrt(i)) packed in a square (12 targets) |

## Task Directory Layout

| Path | Purpose | Visibility |
|---|---|---|
| `task.toml` | Harbor task manifest (resources, timeouts, artifacts, metadata) | Host harness only |
| `instruction.md` | Task specification (objective, constraints, submission contract) | Agent |
| `environment/` | Agent container build context | Agent container |
| `tests/` | Deterministic verifier and isolated verifier image | Offline verifier container only |
| `solution/` | Minimal baseline / smoke-test submission (`oracle` mode) | Oracle verification only |

Note: `E7-factorio` requires supplying a local Factorio 2.0.77 Linux headless binary at `E7-factorio/environment/reference/vendor/factorio` to build its reference sidecar container.

## Integrity Manifest

`dataset/MANIFEST.json` records the byte size and SHA-256 digest of every file in the dataset (checked by `eval/tests/test_dataset_integrity.py`).
