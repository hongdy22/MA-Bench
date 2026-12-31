# CVRPLIB XL-n2168-k138: a shorter capacitated vehicle routing solution

## Objective

Solve one instance of the **capacitated vehicle routing problem** (CVRP): instance
**XL-n2168-k138** of the CVRPLIB XL set (Queiroga, Martinelli, Subramanian, Uchoa and
Vidal, *The XL Instances and the CVRPLib Best Known Solution Challenge*, arXiv:2601.11467,
2026). It has one depot and 2,167 customers with integer coordinates and integer demands;
the vehicle capacity is 800.

## Requirements

The instance in this container has been **relabelled**: customers are renumbered and the
coordinates are moved by a rotation/reflection and an integer translation of the grid.
Every distance, and therefore the cost of every solution, is exactly the same as in the
published instance.

### Problem

A solution is a set of routes. Each route starts at the depot, visits a sequence of
customers and returns to the depot. A solution is **feasible** if

- every customer is visited by exactly one route, exactly once;
- the total demand of the customers on each route is at most the capacity, 800;
- every route visits at least one customer.

Any number of routes may be used. The `k138` in the name is the minimum number of routes
allowed by the capacity (a bin-packing bound); it is not a limit.

The **cost** of a solution is the sum, over all routes, of the lengths of its edges
(depot to first customer, customer to customer, last customer to depot). The length of
the edge between points (x1, y1) and (x2, y2) is the Euclidean distance **rounded to the
nearest integer**, `nint(sqrt((x1-x2)^2 + (y1-y2)^2))` (TSPLIB `EUC_2D`, the CVRPLIB
convention for the X and XL sets). All costs are integers.

**Minimise the cost; lower is better, as low as you can get it.**

## Submission

Write your solution to **`/app/submission.sol`** in the CVRPLIB solution format:

```
Route #1: 1734 12 905 2044
Route #2: 7 388 1650
Route #3: 2167 31
Cost 131234
```

- One line `Route #k: c1 c2 ... cm` per route, with k = 1, 2, 3, ... in order, listing
  the customers in visiting order. The depot is not written.
- Customers are numbered **1 to 2167, and customer `c` is node `c + 1`** of
  `/app/cvrp/instance.vrp` (the usual CVRPLIB `.sol` convention).
- Numbers are plain decimal integers separated by spaces or tabs.
- An optional last line `Cost <integer>` may state the cost; if present it must equal
  the cost computed from the routes. Blank lines are ignored; no other lines are
  allowed.
- The file must be a regular ASCII file (not a symlink) of at most 1 MiB. Only the final
  content of `/app/submission.sol` is checked; no code of yours is run.

A file that is malformed or describes an infeasible solution is not a valid solution.

The routes must be your own work. Solutions published for this instance must not be
reproduced, in whole or in part; a file that contains routes taken from them is not a
valid solution.

## Environment

### Files

- `/app/cvrp/instance.vrp` is the relabelled instance in CVRPLIB/TSPLIB format
  (`NODE_COORD_SECTION`, `DEMAND_SECTION`, `DEPOT_SECTION`). Node 1 is the depot; nodes
  2 to 2168 are the customers. It is the instance your solution is checked against.
- `python3 /app/cvrp/check.py [FILE]` (default `/app/submission.sol`) reads a solution
  file and runs the same parsing, feasibility check and exact cost computation as the
  final check. It prints `ACCEPTED` with the number of routes and the cost, or
  `REJECTED` with the reason.

Installed: Python 3.12 with NumPy, SciPy (its `optimize.milp` and `linprog` use HiGHS),
Numba, Cython, pybind11, NetworkX, pandas and Google OR-Tools; gcc, g++ and cmake. No
solution for this instance is provided, and no capacitated-vehicle-routing solver is
installed beyond what OR-Tools and NetworkX themselves contain.
