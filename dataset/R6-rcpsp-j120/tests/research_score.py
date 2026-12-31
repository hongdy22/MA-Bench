"""Verifier-only numerical primitives for Research scoring v3.

Copy this file into each verifier's build context. Never import it from an agent
checker: numerical anchors and rewards are not agent-facing task information.
"""
from fractions import Fraction
import math

VERSION = '2026-10-29-research-v3'


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        raise ValueError('measurement must be a finite number')
    # Exact integers/rationals need not fit in an IEEE float (e.g. determinants).
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError('measurement must be a finite number')
    return value


def curve(value, anchors, *, coordinate='linear', offset=0,
          worse=None, better=None):
    """Interpolate ordered (raw metric, reward) knots, from worst to best.

    Linear integer/rational inputs stay exact. Log coordinates are an explicit
    property of a frozen problem, never inferred from the observed model scores.
    Boundary rewards default to the first/last knot; callers may declare a lower
    floor or a discrete new-record endpoint. Invalid submissions are handled by
    the verifier, before calling this function.
    """
    value = _finite(value)
    points = tuple(anchors)
    if len(points) < 2 or coordinate not in ('linear', 'log'):
        raise ValueError('invalid trusted curve')
    direction = 1 if points[-1][0] > points[0][0] else -1
    for index, (x, y) in enumerate(points):
        _finite(x); _finite(y)
        if not 0 <= y <= 1 or (coordinate == 'log' and x - offset <= 0):
            raise ValueError('invalid trusted anchor')
        if index and (direction * (x - points[index-1][0]) <= 0
                      or y < points[index-1][1]):
            raise ValueError('nonmonotone trusted curve')
    for boundary in (worse, better):
        if boundary is not None and not 0 <= _finite(boundary) <= 1:
            raise ValueError('invalid trusted boundary reward')
    if worse is not None and worse > points[0][1]:
        raise ValueError('worse boundary exceeds first anchor')
    if better is not None and better < points[-1][1]:
        raise ValueError('better boundary precedes last anchor')
    if direction * (value - points[0][0]) < 0:
        return points[0][1] if worse is None else worse
    if direction * (value - points[-1][0]) > 0:
        return points[-1][1] if better is None else better
    for x, y in points:
        if value == x:
            return y
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if direction * (value - x0) > 0 and direction * (value - x1) < 0:
            if coordinate == 'log':
                ratio = (math.log(value-offset)-math.log(x0-offset)) / (
                    math.log(x1-offset)-math.log(x0-offset))
            else:
                ratio = (Fraction(value-x0, x1-x0)
                         if all(isinstance(v, (int, Fraction)) for v in (value,x0,x1))
                         else (value-x0)/(x1-x0))
            return y0 + (y1-y0)*ratio
    raise ValueError('trusted curve does not cover measurement')


def fixed_mean(scores):
    """Mean over a caller's frozen denominator, including explicit missing zeros."""
    values = tuple(scores)
    if not values or any(not 0 <= _finite(v) <= 1 for v in values):
        raise ValueError('invalid trusted component scores')
    return sum(values, Fraction(0)) / len(values)


def asymptotic_max(value, reference):
    """Above a positive maximization reference, retain headroom without a fake cap.

    Reference -> .90; twice the reference -> .95. Every finite improvement is
    strictly below 1 in exact arithmetic. Validity is the caller's responsibility.
    This is used only when no defensible finite upper endpoint is available.
    """
    value, reference = _finite(value), _finite(reference)
    if not 0 < reference <= value:
        raise ValueError('invalid trusted maximization reference')
    return Fraction(1) - Fraction(1, 10) * Fraction(reference) / Fraction(value)


def bundle_sum(measurements, targets):
    """Sum a complete frozen bundle when the stated objective is a raw total.

    Taking a mean of nonlinear per-item rewards would change that objective.
    Eligibility/validity is checked before this numerical operation.
    """
    expected = tuple(targets)
    if not expected or len(set(expected)) != len(expected) or set(measurements) != set(expected):
        raise ValueError('incomplete trusted objective bundle')
    if any(_finite(v) < 0 for v in measurements.values()):
        raise ValueError('negative trusted bundle measurement')
    return sum((measurements[k] for k in expected), 0)


def stamp(details):
    return {**details, 'scoring_version': VERSION}


def baseline_count(count, baseline, total):
    """Exact count scale: 0 -> 0, certified baseline -> .20, complete pool -> 1.

    The baseline is frozen certificate evidence, not fitted to either arm's
    observed distribution. Counts must already be independently verified/deduped.
    """
    if any(type(v) is not int for v in (count,baseline,total)):
        raise ValueError('target counts must be integers')
    if not 0 < baseline < total or not 0 <= count <= total:
        raise ValueError('invalid trusted target counts')
    return curve(count, ((0,Fraction(0)), (baseline,Fraction(1,5)),
                         (total,Fraction(1))))


def construction_pool(qualities):
    """Equal research cells with exact completion ahead of nonexact portfolios.

    Quality is the task's independently verified [0,1] mathematical progress;
    exactly 1 means an exact solution. Calibration cells are diagnostics only.
    Reserve 1/(N+1) for the mean nonexact progress and N/(N+1) for the exact
    solved fraction. One exact cell contributes 1/N; all-nonexact < 1/(N+1).
    """
    values = tuple(qualities)
    mean = fixed_mean(values)
    return (sum(int(q == 1) for q in values) + mean) / (len(values) + 1)


def decision_pool(middle, middle_total, opened, open_total):
    """Equal decisions within frozen domains; no first-open or weighted-target bonus."""
    if any(type(v) is not int for v in (middle,middle_total,opened,open_total)):
        raise ValueError('decision counts must be integers')
    if not (0 <= middle <= middle_total and 0 <= opened <= open_total
            and middle_total > 0 and open_total > 0):
        raise ValueError('invalid trusted decision counts')
    return Fraction(middle,5*middle_total) + Fraction(4*opened,5*open_total)
