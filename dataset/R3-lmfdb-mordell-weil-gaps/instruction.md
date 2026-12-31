# Non-torsion points on frozen quadratic curves

## Objective

Construct explicit points of infinite order for as many of the listed isogeny
classes as possible. `/app/pool.json` contains 100 fixed representative curves;
`/app/calibration.json` contains one additional public calibration curve. The keys
of their `targets` mappings are the certificate labels. For each label, only the
specified representative curve and defining polynomial are allowed.

## Requirements

These are explicit frozen algebraic models, using the official source author's
defining-polynomial convention. A current independent database basis readback is
not asserted. Empty database generators or analytic metadata do not establish
positive exact rank, global novelty or the existence of a non-torsion point on
every unsolved curve. The mathematical statements to establish concern precisely
the explicit fields and curves in the two input files.

If `field_poly` is `[c0,c1,1]`, work in `K=Q(a)` with
`a²+c1*a+c0=0`. Every `ainvs` pair `[u,v]` denotes `u+v*a`; their order is
`[a1,a2,a3,a4,a6]`. The curve is

`y²+a1*x*y+a3*y=x³+a2*x²+a4*x+a6`.

The point must satisfy the frozen curve equation exactly. `reductions` must be an
array of 2 through 16 objects, each with exactly integer fields `p`, `root`, `order`.
Here `p` is an odd prime at most 1000000, `0<=root<p` satisfies the frozen polynomial
modulo `p`, and `1<=order<=1000000` is the exact order of the reduced affine point.
All coefficient and point denominators must be invertible modulo `p`, and the
reduced curve must be nonsingular. Reduction substitutes `a=root` in `F_p`.

The listed orders must prove non-torsion: there must be a prime `ell` and two listed
reductions, both of characteristic different from `ell`, whose point-order
`ell`-adic valuations differ. At a good reduction the prime-to-characteristic
torsion subgroup injects, so such conflicting constraints rule out a global finite
order. An on-curve point without this exact certificate is insufficient.

## Submission

Write `/app/submission.json` as a UTF-8 JSON object with exactly one key,
`certificates`, whose value is an array of at most 101 certificates. A class label
may occur at most once. A certificate has exactly the keys `label`, `point` and
`reductions`. `point` has exactly `x` and `y`, each a two-element array `[u,v]`
representing an exact field element. Coefficients must be JSON integers or strings
of the form `n` or `n/d`, with signed integer numerator and positive nonzero integer
denominator; floats and booleans are not coefficients. Each rational's reduced
numerator and denominator have at most 2048 bits, and rational strings have at most
2048 characters. JSON integers have at most 620 decimal digits.

The entire portfolio must meet these requirements; it is not interpreted as a
valid subset extracted from a malformed document. Use a regular file, not a
symlink or special file. Its size is at most 4000000 bytes and JSON nesting is at
most 16 levels. Duplicate JSON keys, noninteger JSON numbers and extra schema keys
are not permitted. Submitted search code is not executed as a certificate.

## Environment

The working directory is `/app`. SageMath 10.9 and Python are preinstalled.
