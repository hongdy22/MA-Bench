# Ordered induced matchings

## Objective

For each (n,r) in {(24,3),(32,4),(48,6)}, construct as many ordered matchings
M1,...,Mt as possible on vertices 0,...,n-1. Every matching has exactly r edges
with disjoint endpoints. Edges are unordered pairs of distinct vertices and
cannot occur in more than one matching. For each i, the graph with edge set
Mi∪...∪Mt must induce exactly Mi on the 2r endpoints of Mi. The order is part
of the certificate. Larger t is better in each fixed domain.

## Requirements

The (6,2) domain is also available as a separate small calibration problem with the same
definitions. Behnezhad–Ghafari (FOCS 2024) and Pratt (2025) study the ordered
Ruzsa–Szemerédi problem. Song–Cao (2026) give exact finite results at r=2;
those results do not specify the optima of the three larger-r domains here.

## Submission

Write `/app/submission.json` with exactly one top-level field `entries`, a
list of objects with fields `n`, `r`, `parts`. `parts` is the ordered list
of matchings; each matching is a list of exactly r two-element integer lists.
Use at most three objects for any one (n,r), and at most 12 objects overall.
Every entry must be a complete valid certificate for one listed domain.
The file is a regular UTF-8 JSON file no larger than 1 MiB. Integer fields
are JSON integers, not booleans or floating-point numbers. Duplicate JSON
keys and additional fields are not accepted. An empty `entries` list is
the mechanical format for making no claims.

Every listed entry must be valid; a malformed or invalid entry invalidates the
entire portfolio. An omitted research domain has no submitted result. Calibration
entries are separate from the research domains.

## Environment

The working directory is `/app`. Python, NumPy, SciPy, SymPy, NetworkX,
a C/C++ compiler and standard process-inspection tools are installed.
