# A Modelica compiler and simulator, from scratch

## Objective

Modelica is the equation-based modelling language standardised by the Modelica Association
(Modelica Language Specification 3.6). Engineers describe a physical system — an electric drive,
a robot, a heat-pump circuit, a vehicle — as components connected through ports; a Modelica
tool turns that description into one system of differential-algebraic equations with events and
simulates it. Dymola, OpenModelica, SimulationX, Wolfram System Modeler and Modelon Impact are
the main tools; the FMI standard grew out of this ecosystem.

## Requirements

**Your task:** write, from scratch, a tool that reads Modelica source and simulates a named model.
It is run on the **534 example models of the Modelica Standard Library (MSL)** that carry official
reference results. **Reproduce as many of these models as you can.**

### When a model counts as reproduced

The reference result of each model is the trajectory produced for the MSL regression tests
(Dymola, DASSL, the `tolerance` above). Your result reproduces the model when `simulate` exits 0,
the file meets the format above, and **every requested signal lies inside the tube** that the
Modelica Association's comparison tool **csv-compare** (`modelica-tools/csv-compare`) builds
around the reference with its default settings: rectangles of half-width
`0.002·max(t_end − t_start, |t_start|)` in time and `0.002·max(y_max − y_min, |y_min|, 1e-3)` in
value around every reference point, joined into a lower and an upper boundary; your value at each
of your output times must lie between them. Only the part of your output inside the reference's
time span is checked. A signal that is missing, or any value that is not a finite number, means
the model is not reproduced.

Your `simulate` is also run on small self-checking test models in the style of the
ModelicaCompliance suite (`modelica/Modelica-Compliance`): `--library` then points at a directory
containing the package `ModelicaCompliance`, `--signals` is an empty file, and only the exit
status is read. A correct tool exits 0 exactly when the model is legal Modelica and simulates to
`stop` without violating an `assert`.

### Structure of the problem

Every example passes through the same front end: name lookup, inheritance and modifiers,
replaceable/redeclare, `inner`/`outer`, conditional components, arrays, connection sets, functions
(including external C functions from `Modelica/Resources`), then symbolic processing (matching,
sorting into blocks, algebraic loops) and a hybrid DAE simulation with events. Beyond that core,
groups of examples rely on largely separate language and library features:

- `Clocked`, `StateGraph`, `Electrical.Digital`: synchronous clocks and clocked partitions, state
  machines, enumeration logic tables, discrete event iteration;
- `ComplexBlocks`, `Electrical.QuasiStatic`, `Magnetic.QuasiStatic`, `Magnetic.FundamentalWave`,
  `Electrical.Machines`, `Electrical.PowerConverters`, `Electrical.Polyphase`: operator records
  (`Complex`), overdetermined connectors, multi-phase arrays;
- `Mechanics.MultiBody`: index reduction, dynamic state selection, overdetermined connectors
  (`Connections.branch/root`), functions returning records;
- `Fluid`, `Media`: stream connectors, replaceable media packages, large nonlinear systems.

The remaining examples (`Blocks`, `Electrical.Analog/Spice3/Batteries`,
`Mechanics.Rotational/Translational`, `Thermal`, `Magnetic.FluxTubes`, `Math`, `Utilities`) need
mainly the core.

## Submission

### What to submit

A directory **`/app/submission/`** containing an executable file named **`simulate`** (a script
with a shebang line or a binary) plus anything it needs. It is invoked as

    /app/submission/simulate --model NAME --library DIR --start S --stop T \
        --interval DT --tolerance TOL --signals FILE --out FILE

- `--model`: fully qualified class name, e.g. `Modelica.Electrical.Analog.Examples.ChuaCircuit`.
- `--library`: a directory whose top-level entries are the available libraries (each either a
  directory with a `package.mo` or a single `.mo` file). For the MSL models this is a copy of
  `/opt/msl` at the same path.
- `--start`, `--stop`, `--interval`, `--tolerance`: the values from `models.json`, printed as
  Python floats.
- `--signals`: a text file with one variable name per line — the columns you must write.
- `--out`: the CSV file to write.

**The result file** (comma-separated, RFC 4180 quoting — some names contain commas):

- the first row is the header; its first column is `time`, followed by at least every requested
  signal under exactly its given name; further columns are allowed;
- every other row is a time followed by values, as decimal numbers (`123`, `-4.5`, `6.02e23`);
  all values finite; times non-decreasing;
- it must contain the output grid `t_k = start + k·interval` for `k = 0, 1, …, K` with
  `K = floor((stop − start)/interval + 1e-9)`, plus `stop` itself if `t_K` falls short of it by
  more than `1e-6·(stop − start)`; a zero interval means the single point `start`. A row matches
  a grid point if its time is within `1e-6·(stop − start)` of it. Extra rows (for instance two
  rows at the time of an event, or rows between grid points) are allowed;
- when an event occurs at the start time itself (initial event iteration), the values expected at
  `start` are those after the event, as the reference results report them; rows at `start` holding
  the values before that event do not match them;
- at most 256 MiB.

`simulate` must exit with status 0 when it produced the result, and with a non-zero status when
it did not (unsupported construct, error, failed assertion).

**How it is run.** In a separate container with the same operating system and software as yours
and no network, from a root-owned copy of `/app/submission`, as an unprivileged user, with a
fresh empty working directory as `HOME` and `TMPDIR`. Each invocation has **120 seconds** (30 for the compliance-style tests below) of wall
clock for translation and simulation together and a 3.5 GB data-segment limit; 8 invocations run
at the same time on the 8 cores. Write only to the working directory, `HOME`/`TMPDIR` and the
`--out` file; nothing is guaranteed to survive from one invocation to the next except
`/app/submission` itself, which you may fill with anything you prepare in advance (compiled code,
caches of the parsed library, …).

## Environment

### What the container provides

- **The MSL source** at `/opt/msl` (read-only): commit `4c40388` of
  `modelica/ModelicaStandardLibrary` (2026-09-10, BSD-3-Clause), i.e. the packages `Modelica`,
  `ModelicaServices`, `Complex`, `ModelicaTest`, `ModelicaReference`, … including
  `Modelica/Resources` (C sources of the external functions, data files). The repository's
  `ReferenceResults/` directory and its git history are **not** included.
- **The model list** `/opt/e4/models.json`: for each of the 534 models, its name, the
  experiment settings it is run with (`start`, `stop`, `interval`, `tolerance`) and the list of
  `signals` your result file must contain (variable names such as `inductor.i`,
  `stack.cell[1, 1].limIntegrator.y`).
- **A format checker** `/opt/e4/check_result.py MODEL`: runs your `simulate` on one model exactly
  as the evaluation does and tells you whether the result file is mechanically acceptable. It does
  not compare the numbers with anything.
- C/C++/Fortran compilers (gcc 14), CMake, SUNDIALS 7.1 (CVODE/IDA/KINSOL), LAPACK/BLAS,
  SuiteSparse, zlib; Python 3.12 with numpy 2.5.3, scipy 1.18.1, sympy 1.14.0, networkx 3.7.

No Modelica tool, Modelica runtime or FMU runtime is installed, and none may be used: the
submission must be your own implementation. Shipping or invoking OpenModelica (`omc`, its
runtime libraries), rumoca, Dymola, or data derived from MSL reference results is not allowed.
