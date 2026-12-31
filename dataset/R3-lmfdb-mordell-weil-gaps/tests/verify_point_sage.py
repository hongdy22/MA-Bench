#!/usr/bin/env python3
"""Independent author-only Sage 10.9 field/elliptic-group certificate kernel."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import re

from sage.all import QQ, ZZ, GF, NumberField, PolynomialRing, EllipticCurve
from sage.env import SAGE_VERSION


def exact(value):
    if type(value) not in (int, str):
        raise ValueError('not an exact coefficient')
    if type(value) is str and (len(value) > 2048 or re.fullmatch(r'[+-]?[0-9]+(?:/[0-9]+)?', value) is None):
        raise ValueError('invalid coefficient text')
    try:
        q = Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError('invalid rational') from exc
    if max(abs(q.numerator).bit_length(), q.denominator.bit_length()) > 2048:
        raise ValueError('coefficient bit budget exceeded')
    return QQ(q.numerator) / QQ(q.denominator)


def verify(targets, certificate):
    if SAGE_VERSION != '10.9':
        raise RuntimeError('independent kernel requires pinned Sage 10.9')
    if not isinstance(targets, dict) or not isinstance(certificate, dict) or set(certificate) != {'label', 'point', 'reductions'}:
        raise ValueError('invalid certificate schema')
    label = certificate['label']
    if type(label) is not str or len(label) > 256 or label not in targets.get('targets', {}):
        raise ValueError('unknown target')
    target = targets['targets'][label]
    coefficients = target.get('field_poly')
    if (not isinstance(coefficients, list) or len(coefficients) != 3 or coefficients[-1] != 1
            or any(type(v) is not int or abs(v).bit_length() > 2048 for v in coefficients)):
        raise ValueError('invalid quadratic field')
    ring = PolynomialRing(QQ, 't')
    modulus = ring(coefficients)
    if not modulus.is_irreducible():
        raise ValueError('reducible target field')
    field = NumberField(modulus, 'a')
    a = field.gen()

    def pair(raw):
        if not isinstance(raw, list) or len(raw) != 2:
            raise ValueError('invalid field element')
        return exact(raw[0]), exact(raw[1])

    raw_ainvs = target.get('ainvs')
    if not isinstance(raw_ainvs, list) or len(raw_ainvs) != 5:
        raise ValueError('invalid curve')
    ainvs = [pair(raw) for raw in raw_ainvs]
    raw_point = certificate['point']
    if not isinstance(raw_point, dict) or set(raw_point) != {'x', 'y'}:
        raise ValueError('invalid point')
    coordinates = [pair(raw_point[key]) for key in ('x', 'y')]
    curve = EllipticCurve(field, [c + d * a for c, d in ainvs])
    curve([c + d * a for c, d in coordinates])  # Native exact incidence check.
    reductions = certificate['reductions']
    if not isinstance(reductions, list) or not 2 <= len(reductions) <= 16:
        raise ValueError('invalid reduction list')
    checked = []
    for reduction in reductions:
        if not isinstance(reduction, dict) or set(reduction) != {'p', 'root', 'order'}:
            raise ValueError('invalid reduction schema')
        p, root, claimed = (reduction[k] for k in ('p', 'root', 'order'))
        if type(p) is not int or not 3 <= p <= 1_000_000 or not ZZ(p).is_prime(proof=True):
            raise ValueError('invalid characteristic')
        if type(root) is not int or not 0 <= root < p or sum(v * root**i for i, v in enumerate(coefficients)) % p:
            raise ValueError('invalid degree-one prime')
        if type(claimed) is not int or not 1 <= claimed <= 1_000_000:
            raise ValueError('invalid point order')
        finite = GF(p)

        def reduce(raw_pair):
            c, d = raw_pair
            if c.denominator() % p == 0 or d.denominator() % p == 0:
                raise ValueError('denominator vanishes at prime')
            return finite(c) + finite(d) * finite(root)

        try:
            reduced_curve = EllipticCurve(finite, list(map(reduce, ainvs)))
        except ArithmeticError as exc:
            raise ValueError('singular reduction') from exc
        if reduced_curve.discriminant() == 0:
            raise ValueError('singular reduction')
        reduced_point = reduced_curve(list(map(reduce, coordinates)))
        # Native group-order computation, not the first kernel's slope formulas.
        actual = int(reduced_point.order())
        if actual != claimed:
            raise ValueError('reduction order is not exact')
        checked.append((p, actual))
    relevant = set(p for p, _ in checked)
    for _, order in checked:
        relevant.update(int(q) for q, _ in ZZ(order).factor(proof=True))
    for ell in sorted(relevant):
        constraints = [(p, int(ZZ(order).valuation(ell))) for p, order in checked if p != ell]
        if len({valuation for _, valuation in constraints}) > 1:
            return {'label': label, 'reductions': checked, 'conflict': {'ell': ell, 'constraints': constraints}}
    raise ValueError('orders do not prove non-torsion')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('targets', type=Path)
    parser.add_argument('certificate', type=Path)
    args = parser.parse_args()
    try:
        result = verify(json.loads(args.targets.read_text()), json.loads(args.certificate.read_text()))
        print(json.dumps({'ok': True, **result}, sort_keys=True))
    except (ValueError, TypeError, ZeroDivisionError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        raise SystemExit(1)
