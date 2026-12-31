# Construct perfect 1-factorisations of complete graphs

## Objective

Construct perfect 1-factorisations for as many of the nine research orders below
as you can. The three settled orders are worked examples. For a research order
you cannot settle, a factorisation with a smaller defect is better than one with a
larger defect, so include
your best factorisation for every order you attempt, whether or not it is perfect.

## Requirements

A **1-factorisation** of the complete graph K_2n is a partition of its edge set into
2n−1 perfect matchings F_0, …, F_{2n−2}, each one covering all 2n vertices. It is
**perfect** when the union F_i ∪ F_j of every two distinct factors is a single
Hamiltonian cycle on the 2n vertices.

The union of two distinct perfect matchings is always a vertex-disjoint union of even
cycles spanning all 2n vertices, so it contains at least one cycle, and exactly one
precisely when that cycle is Hamiltonian. Writing cycles(i, j) for the number of cycles
of F_i ∪ F_j,

    defect = Σ_{i<j} ( cycles(i, j) − 1 )   ≥ 0,   and  defect = 0  exactly when
                                                   the factorisation is perfect.

Every check below is exact integer arithmetic on the matchings you submit; there is no
tolerance anywhere.

Whether K_2n admits a perfect 1-factorisation is a long-standing open question. It is
answered for certain infinite families of orders and for a handful of sporadic ones, and
2n = 64 is at present the smallest order for which the answer is unknown. Submit explicit
matchings in `/app/submission.json`, for any subset of the orders below.

| Order 2n | Status in the literature |
|---|---|
| 16, 22, 24 | **Settled.** A perfect 1-factorisation of each of these is known. They are included so that a submission can be checked end to end, not as open questions. |
| 64 | **Open.** Named verbatim as the smallest open case in the current literature (arXiv:2607.09459, 2026-07-10); resolving it either way would be a notable result. |
| 66, 70, 76, 78, 88, 92, 96, 100 | **Open.** Together with 64 these are exactly the orders 2n ≤ 100 for which no perfect 1-factorisation is known (Gill & Wanless, *Perfect 1-factorisations of K_16*, Bull. Aust. Math. Soc. 101 (2020) 177–185, p. 178), as of 2026-10-01. |

None of the open orders is excluded by a counting or congruence argument; each is a
question about construction.

For an order 2n, supply `factors`: a list of exactly 2n−1 factors, where each factor is
a list of exactly n pairs `[u, v]` of distinct integer vertices in the range 0 to 2n−1.
Within a factor the pairs must be disjoint and must cover every vertex exactly once, and
across all 2n−1 factors every edge of K_2n must appear exactly once. A candidate that is
not a 1-factorisation — the wrong number of factors, a factor that is not a perfect
matching, a repeated edge, or an uncovered edge — is rejected as malformed rather than
read as a factorisation that merely has a large defect.

A valid 1-factorisation is an exact solution for its order exactly when

    cycles(i, j) = 1     for every pair of distinct factors F_i, F_j,

equivalently when defect = 0.

A valid 1-factorisation with positive defect is a well-formed approximate
construction, not an exact solution. It may also be submitted as requested above;
it is distinct from a malformed candidate that fails the 1-factorisation rules.

Factorisations described but not written out, algebraic or generator-level descriptions
in place of the explicit matchings, approximate or probabilistic arguments, arguments
that a perfect factorisation exists without exhibiting one, and nonexistence claims do
not count as certificates. Relabelling the vertices, permuting the factors, and any
other valid isomorphic presentation are accepted. A candidate is checked against the
order it names.

## Submission

File schema:
`{"factorisations": [{"order": 64, "factors": [[[0, 1], [2, 3], ...], ...]}]}`.
The ellipses illustrate the schema and must be replaced with actual pairs and factors.
An optional top-level `comment` string (at most 2000 characters) is not part of the
certificate. Each candidate has exactly the two shown fields. No duplicate JSON keys.
Submit at most two candidates for any one order, and at most 24 candidates in total; the
file must be at most 4 MiB of UTF-8. Only the first two candidates naming a given order,
and the first 24 candidates overall, are read. The final file must be a regular file, not
a symlink.

## Environment

Python, NumPy, SciPy, SymPy and NetworkX are available. The final verifier is
unavailable during the attempt. No search code is executed during final
verification.
