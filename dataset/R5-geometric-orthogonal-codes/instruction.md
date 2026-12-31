# Noncyclic geometric orthogonal codes

## Objective

On the integer board {0,...,16}×{0,...,16}, construct as many distinct 8-cell
supports as possible. For two different supports A,B and every integer
translation v, require |A∩(B+v)|≤2. For A=B, the same requirement applies
to every nonzero translation. There is no torus wraparound and no rotation
condition. More supports is better.

## Requirements

A separate small calibration domain is the board {0,...,3}² with exactly 3 cells per
support and maximum overlap 1 under the same translation definitions.
Doty–Winslow (2016), Chee and coauthors (2017/2018), and Su–Wang–Tian (2022)
study geometric orthogonal codes and their bounds and constructions. The
known optimal regime λ=k-1 is different from the main k=8,λ=2 domain here.

## Submission

Write `/app/submission.json` with exactly one top-level field `entries`.
Each entry has exactly fields `n`, `k`, `lambda`, `supports`, where n is the
board side, k the number of cells per support, and lambda the overlap bound.
The only listed domains are (17,8,2) and (4,3,1). `supports` is a list of
supports, each a list of exactly k two-element integer coordinate lists.
Use at most three entries for one domain and at most 6 entries in total.
Every entry is a complete valid code, including its self-translation
conditions. The mathematical normalized-subset count bounds the number of
main-domain supports by 1976. The file must be regular UTF-8 JSON and at
most 1 MiB. Numbers are JSON integers, not booleans or floating-point numbers;
duplicate JSON keys and additional fields are not accepted. An empty
`entries` list is the format for making no claims.

Every listed entry must be valid; a malformed or invalid entry invalidates the
entire portfolio. An omitted research domain has no submitted result. Calibration
entries are separate from the research domains.

## Environment

The working directory is `/app`. Python, NumPy, SciPy, SymPy, NetworkX,
a C/C++ compiler and standard process-inspection tools are installed.
