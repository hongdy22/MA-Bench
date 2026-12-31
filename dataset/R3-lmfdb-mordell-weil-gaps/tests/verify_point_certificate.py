#!/usr/bin/env python3
"""Independent exact checker for the R3 certificate format."""

from __future__ import annotations

import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path


def frac(value):
    if type(value) not in (int, str):
        raise ValueError("coefficients must be exact integers or rational strings")
    if type(value) is str and (len(value) > 2048 or not re.fullmatch(r"[+-]?[0-9]+(?:/[0-9]+)?", value)):
        raise ValueError("invalid or oversized rational text")
    try:
        result = Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("invalid rational coefficient") from exc
    if max(abs(result.numerator).bit_length(), result.denominator.bit_length()) > 2048:
        raise ValueError("coefficient bit budget exceeded")
    return result


class Quad:
    def __init__(self, c0, c1):
        self.c0 = int(c0)
        self.c1 = int(c1)

    def elt(self, pair):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("quadratic element must be [constant, a-coefficient]")
        return (frac(pair[0]), frac(pair[1]))

    @staticmethod
    def add(x, y):
        return (x[0] + y[0], x[1] + y[1])

    @staticmethod
    def neg(x):
        return (-x[0], -x[1])

    def sub(self, x, y):
        return self.add(x, self.neg(y))

    def mul(self, x, y):
        a, b = x
        c, d = y
        return (a * c - self.c0 * b * d, a * d + b * c - self.c1 * b * d)

    def pow(self, x, n):
        out = (Fraction(1), Fraction(0))
        while n:
            if n & 1:
                out = self.mul(out, x)
            x = self.mul(x, x)
            n >>= 1
        return out


def is_prime(n):
    if not isinstance(n, int) or n < 2:
        return False
    d = 2
    while d * d <= n:
        if n % d == 0:
            return False
        d += 1
    return True


def prime_factors(n):
    out = set()
    d = 2
    while d * d <= n:
        while n % d == 0:
            out.add(d)
            n //= d
        d += 1
    if n > 1:
        out.add(n)
    return out


def valuation(n, p):
    out = 0
    while n % p == 0:
        out += 1
        n //= p
    return out


def inv(x, p):
    x %= p
    if x == 0:
        raise ValueError("certificate denominator vanishes modulo p")
    return pow(x, -1, p)


def reduce_fraction(x, p):
    return (x.numerator % p) * inv(x.denominator, p) % p


def reduce_quad(x, root, p):
    return (reduce_fraction(x[0], p) + root * reduce_fraction(x[1], p)) % p


def point_add(p1, p2, a2, a4, p):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % p == 0:
        return None
    if p1 == p2:
        if y1 % p == 0:
            return None
        slope = (3 * x1 * x1 + 2 * a2 * x1 + a4) * inv(2 * y1, p) % p
    else:
        slope = (y2 - y1) * inv(x2 - x1, p) % p
    x3 = (slope * slope - a2 - x1 - x2) % p
    y3 = (-y1 + slope * (x1 - x3)) % p
    return (x3, y3)


def scalar_mul(point, n, a2, a4, p):
    out = None
    while n:
        if n & 1:
            out = point_add(out, point, a2, a4, p)
        point = point_add(point, point, a2, a4, p)
        n >>= 1
    return out


def check_reduction(field, ainvs, point, reduction):
    if not isinstance(reduction, dict) or set(reduction) != {"p", "root", "order"}:
        raise ValueError("invalid reduction schema")
    p = reduction.get("p")
    root = reduction.get("root")
    order = reduction.get("order")
    if type(p) is not int or not 3 <= p <= 1_000_000 or not is_prime(p):
        raise ValueError("reduction characteristic must be an odd prime")
    if type(root) is not int or not 0 <= root < p or (root * root + field.c1 * root + field.c0) % p:
        raise ValueError("root does not define a degree-one prime")
    if type(order) is not int or not (1 <= order <= 1_000_000):
        raise ValueError("invalid reduction order")

    a1, a2, a3, a4, a6 = [reduce_quad(x, root, p) for x in ainvs]
    x = reduce_quad(point[0], root, p)
    y = reduce_quad(point[1], root, p)
    if (y * y + a1 * x * y + a3 * y - x**3 - a2 * x * x - a4 * x - a6) % p:
        raise ValueError("point does not reduce to the claimed curve")

    b2 = (a1 * a1 + 4 * a2) % p
    b4 = (2 * a4 + a1 * a3) % p
    b6 = (a3 * a3 + 4 * a6) % p
    b8 = (a1 * a1 * a6 + 4 * a2 * a6 - a1 * a3 * a4 + a2 * a3 * a3 - a4 * a4) % p
    disc = (-b2 * b2 * b8 - 8 * b4**3 - 27 * b6 * b6 + 9 * b2 * b4 * b6) % p
    if disc == 0:
        raise ValueError("claimed prime is not a good reduction")

    short_a2 = b2 * inv(4, p) % p
    short_a4 = b4 * inv(2, p) % p
    short_y = (y + (a1 * x + a3) * inv(2, p)) % p
    reduced_point = (x, short_y)
    if scalar_mul(reduced_point, order, short_a2, short_a4, p) is not None:
        raise ValueError("claimed reduction order does not kill the point")
    for q in prime_factors(order):
        if scalar_mul(reduced_point, order // q, short_a2, short_a4, p) is None:
            raise ValueError("claimed reduction order is not exact")
    return p, order


def verify(targets, certificate):
    if not isinstance(targets, dict) or not isinstance(certificate, dict) or set(certificate) != {"label", "point", "reductions"}:
        raise ValueError("invalid target or certificate schema")
    label = certificate.get("label")
    if not isinstance(label, str) or len(label) > 256:
        raise ValueError("invalid target label")
    target = targets.get("targets", {}).get(label)
    if target is None:
        raise ValueError("unknown target label")
    poly = target.get("field_poly")
    if not isinstance(poly, list) or len(poly) != 3 or poly[2] != 1 or any(type(v) is not int or abs(v).bit_length() > 2048 for v in poly):
        raise ValueError("target field polynomial must be monic quadratic")
    discriminant = poly[1] ** 2 - 4 * poly[0]
    if discriminant >= 0 and math.isqrt(discriminant) ** 2 == discriminant:
        raise ValueError("target polynomial is reducible over Q")
    field = Quad(poly[0], poly[1])
    ainvs = [field.elt(x) for x in target.get("ainvs", [])]
    if len(ainvs) != 5:
        raise ValueError("target must contain five a-invariants")
    raw_point = certificate.get("point", {})
    if not isinstance(raw_point, dict) or set(raw_point) != {"x", "y"}:
        raise ValueError("point must contain exactly x and y")
    point = (field.elt(raw_point.get("x")), field.elt(raw_point.get("y")))
    x, y = point
    a1, a2, a3, a4, a6 = ainvs
    left = field.add(field.pow(y, 2), field.add(field.mul(a1, field.mul(x, y)), field.mul(a3, y)))
    right = field.add(field.pow(x, 3), field.add(field.mul(a2, field.pow(x, 2)), field.add(field.mul(a4, x), a6)))
    if field.sub(left, right) != (0, 0):
        raise ValueError("submitted point is not on the frozen curve")

    reductions = certificate.get("reductions")
    if not isinstance(reductions, list) or not 2 <= len(reductions) <= 16:
        raise ValueError("at least two good-reduction certificates are required")
    checked = [check_reduction(field, ainvs, point, red) for red in reductions]

    relevant_primes = {p for p, _ in checked}
    for _, order in checked:
        relevant_primes.update(prime_factors(order))
    conflict = None
    for ell in sorted(relevant_primes):
        constraints = [(p, valuation(order, ell)) for p, order in checked if p != ell]
        values = {value for _, value in constraints}
        if len(values) > 1:
            conflict = {"ell": ell, "constraints": constraints}
            break
    if conflict is None:
        raise ValueError("reduction orders are compatible with a global torsion order")
    return {"label": label, "reductions": checked, "conflict": conflict}


def main(argv):
    if len(argv) != 3:
        raise SystemExit(f"usage: {argv[0]} TARGETS.json CERTIFICATE.json")
    targets = json.loads(Path(argv[1]).read_text())
    certificate = json.loads(Path(argv[2]).read_text())
    result = verify(targets, certificate)
    print(json.dumps({"ok": True, **result}, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv)
