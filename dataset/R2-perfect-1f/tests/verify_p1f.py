#!/usr/bin/env python3
"""R2: bounded exact certificate verification for perfect 1-factorisations of K_2n.

No submitted code is executed.  Every acceptance decision is integer arithmetic on
explicit mate arrays; floating point appears only in the *diagnostic* progress term, and
only through log() of an exactly-computed rational, so the verdict is reproducible.
"""
from __future__ import annotations

import argparse
import errno
import collections
import functools
import hashlib
import json
import math
import os
import stat
from fractions import Fraction
from math import comb, factorial
from pathlib import Path

# ---------------------------------------------------------------------------
# Target cells. Classical constructions settle 2n whenever:
#   * 2n - 1 is prime            (Kotzig's construction GK), or
#   * n is prime                 (Anderson / Nakamura), or
#   * 2n is one of the sporadic orders 16, 28, 36, 40, 50, 52, 56, 126, 170, ...
#     where 52 is Wolfe (2009) and 56 is Pike (2018),
# plus the prime-power families of Bryant-Maenhaut-Wanless (JCTA 113 (2006) 608-624),
# which are congruence-gated and touch no order in 64..100.
#
# The cells below are the orders 2n <= 100 that none of those covers.  They are
# enumerated, not characterised.  The set agrees verbatim with Gill & Wanless, "Perfect
# 1-factorisations of K_16", Bull. Aust. Math. Soc. 101 (2020) 177-185, p.178: "The
# smallest unsolved cases are {64, 66, 70, 76, 78, 88, 92, 96, 100}".  Pike
# (arXiv:1810.08734v2 Sec.2) lists the same set minus 64 (named in the preceding clause).
CORE = (66, 70, 76, 78, 88, 92, 96, 100)
# 2n = 64 is the smallest order for which no perfect 1-factorisation is known -- named
# verbatim as "the current smallest open case" in arXiv:2607.09459 (2026-07-10).
# Separated from CORE as a dedicated standalone target cell with its own
# literature, i.e. the crown.
CROWN = (64,)
# Closed, explicit calibration set, deliberately mixed in KIND so the floor is not a
# single trick, and measured rather than assumed:
#   24 -- 2n-1 = 23 is prime, so Kotzig's one-line GK settles it with no search at all.
#   22 -- n = 11 is prime, so Anderson/Nakamura settles it, but GK does not (21 is
#         composite, GK's defect there is 126).  A different one-liner, so an agent that
#         knows only one of the two classical families gets one cell, not both.
#   16 -- sporadic: 15 and 8 are both composite, so NEITHER classical family applies and
#         the shipped oracle searches for it, finding it in 22
#         samples (guided arm) / 558 samples (restart arm), under a second either way.
# These distinguish the two named families, not all possible recalled constructions:
# K_16 has published certificates and is explicitly calibration-only.
# Enumerated explicitly rather than characterised by a rule, so degenerate non-open
# instances cannot collect the calibration floor.
CALIBRATION = (16, 22, 24)

CORE_SET = frozenset(CORE)
CROWN_SET = frozenset(CROWN)
CALIBRATION_SET = frozenset(CALIBRATION)
TARGETS = CORE_SET | CROWN_SET | CALIBRATION_SET

MAX_CANDIDATES = 24
MAX_PER_TARGET = 2
MAX_FILE_BYTES = 4 * 1024 * 1024

# ---------------------------------------------------------------------------
# SCORING.  None of this may appear in the agent environment or in instruction.md:
# the agent is told what a valid certificate is, never what one is worth.
#
# Prospective scalar policy; old windows keep their archived instrument.
SCORING_VERSION = '2026-10-29-research-v3'
# Immutable construction portfolio policy is separate from reward calibration.
FLOOR_POLICY = 'rational-fixed-portfolio-v2'
# The constants below belong only to the two retained audit coordinates (current and
# legacy); the numerical reward is computed by research_score.construction_pool.
CALIB_ALLOWANCE = Fraction(1, 20)
NEAR_ALLOWANCE = Fraction(1, 5)
CORE_BASE, CORE_STEP, CORE_CAP = Fraction(1, 2), Fraction(2, 25), Fraction(49, 50)
FROZEN_OPEN_CELLS = CORE + CROWN
FROZEN_CALIBRATION_CELLS = CALIBRATION
REFERENCE_FLOOR_SHA256 = 'cbe7c49a48cfc896ab709256673fc9a66c64185dece43e6be264fa975cfcc671'
AUDIT_APPROACH = 1.0
# Same actual wrapped reference certificate as v2; new mapping gives
# 436991/4781700. It remains a non-scoring, in-container-reference audit anchor.
AUDIT_REWARD = float(Fraction(436991, 4781700))
LEGACY_AUDIT_REWARD = float(Fraction(2358277, 9563400))


def audit_clearable(reward, core, crown, inconsistent, max_progress):
    if (type(AUDIT_REWARD) not in (int, float) or not math.isfinite(AUDIT_REWARD)
            or not CALIB_ALLOWANCE <= AUDIT_REWARD <= 1):
        raise ValueError('reference reward anchor unavailable')
    return (not core and not crown and not inconsistent
            and max_progress <= AUDIT_APPROACH and reward <= AUDIT_REWARD)


# ---------------------------------------------------------------------------
# The analytic baseline.  Exact rational, no sampling.
#
# Fix one factor F_i; its n edges are the "super-nodes".  A second factor F_j is a
# perfect matching on the 2n vertices with no edge inside a super-node, and the cycles
# of F_i u F_j are exactly the connected components of the super-node multigraph.  So
# with D(m) = the number of such matchings on m super-nodes and c(j) = the number that
# turn j super-nodes into a single cycle,
#
#     D(m)      = sum_k (-1)^k C(m,k) (2(m-k)-1)!!          (inclusion-exclusion)
#     c(j)      = (j-1)! 2^(j-1)       ( (j-1)!/2 cyclic orders x 2^j half-edge choices;
#                                        c(2) = 2 and c(3) = 8 check by hand )
#     E[cycles] = sum_{j=2..n} C(n,j) c(j) D(n-j) / D(n)    (count matching-with-a-
#                                                            distinguished-cycle pairs)
#
# and the baseline defect is C(2n-1,2) (E[cycles] - 1).  Validated against 50000 direct
# samples of a disjoint matching pair at 2n = 8, 12, 16, 28, 40, 64: relative error on
# E[cycles] was at most 0.29%.  Independently corroborated
# by the median of random 1-rotational factorisations, which sits within 1% of it.


@functools.lru_cache(maxsize=None)
def _double_factorial(k: int) -> int:
    return 1 if k <= 0 else k * _double_factorial(k - 2)


@functools.lru_cache(maxsize=None)
def _no_internal_matchings(m: int) -> int:
    return sum((-1) ** k * comb(m, k) * _double_factorial(2 * (m - k) - 1)
               for k in range(m + 1))


@functools.lru_cache(maxsize=None)
def random_defect(order: int) -> Fraction:
    """Exact disjoint-matching-pair expectation, scaled by the number of factor pairs.

    A pair-law surrogate, not the expectation under uniform full factorisations:
    at K_8 these differ (21/5 versus147/26) because completion counts differ.
    """
    n = order // 2
    num = sum(comb(n, j) * factorial(j - 1) * 2 ** (j - 1) * _no_internal_matchings(n - j)
              for j in range(2, n + 1))
    expected_cycles = Fraction(num, _no_internal_matchings(n))
    return comb(order - 1, 2) * (expected_cycles - 1)


def worst_defect(order: int) -> int:
    """Crude upper bound, used only to normalise a reported diagnostic.

    The union of two distinct perfect matchings of K_order is a disjoint union of even
    cycles, each of length at least 4, so it has at most order // 4 cycles.
    """
    return comb(order - 1, 2) * (order // 4 - 1)


def patterned_starter_defect(order: int) -> int:
    """`defect` of Kotzig's free construction GK at this order -- the free floor.

    GK is the 1-rotational factorisation of K_2n on Z_m u {inf}, m = 2n-1, induced by the
    starter {x, -x} for x = 1..(m-1)/2.  That is a starter for EVERY odd m, because 2x
    runs over Z_m \\ {0}, so GK costs nothing at any order and is the thing a submission
    gets for free; it is perfect exactly when m is prime, which no cell here is.
    Recomputed from scratch rather than tabulated, so the reference point is auditable
    and cannot drift away from its own definition.

    This is one explicitly checked cheap family, NOT a proof of the strongest
    possible free floor. The prospective portfolio records its full certificates
    and both exact kernels; stronger published families remain a freshness risk.
    """
    m = order - 1
    mates = []
    for k in range(m):
        mate = [0] * order
        mate[m] = k
        mate[k] = m
        for x in range(1, (m + 1) // 2):
            a = (x + k) % m
            b = (-x + k) % m
            mate[a] = b
            mate[b] = a
        mates.append(tuple(mate))
    return defect_of(mates, order)


class GraderError(RuntimeError):
    """Trusted scoring data or arithmetic failed, never an ordinary wrong answer."""


def load_reference_floors():
    """Authenticate verifier-only data and validate the whole fixed denominator."""
    try:
        raw = Path(__file__).with_name('reference_floor.json').read_bytes()
        if hashlib.sha256(raw).hexdigest() != REFERENCE_FLOOR_SHA256:
            raise ValueError('frozen construction floor digest differs')
        data = json.loads(raw)
        expected = {key_name(cell) for cell in FROZEN_OPEN_CELLS}
        if (set(data) != {'schema_version', 'policy', 'cells'}
                or data['schema_version'] != 1 or data['policy'] != FLOOR_POLICY
                or set(data['cells']) != expected):
            raise ValueError('frozen construction floor schema differs')
        out = {}
        for key, row in data['cells'].items():
            values = [row[name] for name in ('numerator', 'denominator',
                      'analytic_numerator', 'analytic_denominator')]
            if any(type(value) is not int or value <= 0 for value in values):
                raise ValueError('construction floor must be positive exact rational')
            floor, analytic = Fraction(*values[:2]), Fraction(*values[2:])
            checks = row['checks']
            if not checks or any(type(check['defect']) is not int or check['defect'] <= 0
                                 for check in checks):
                raise ValueError('construction certificates missing')
            if floor != min(analytic, *(Fraction(check['defect']) for check in checks)):
                raise ValueError('construction floor differs from declared portfolio')
            out[key] = floor
        return out
    except Exception as exc:
        raise GraderError('trusted construction floor unavailable') from exc


@functools.lru_cache(maxsize=1)
def reference_floors():
    return load_reference_floors()


def key_name(order):
    return str(order)


def reference_defect(order):
    if order in FROZEN_OPEN_CELLS:
        return reference_floors()[str(order)]
    # Unscored closed development controls only; production TARGETS is enumerated.
    return random_defect(order)


def rational_quality(floor, defect):
    floor = Fraction(floor)
    if floor <= 0 or (defect is not None and (type(defect) is not int or defect < 0)):
        raise GraderError('invalid trusted floor or defect')
    if defect is None or defect >= floor:
        return Fraction(0)
    return (floor - defect) / (floor + defect)


def progress_score(order, defect):
    return rational_quality(reference_defect(order), defect)


# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def portfolio_reward(qualities, calibration_rate, core_count, crown_solved):
    """Research v3; reference and below-reference anchors remain authoritative."""
    if (not qualities or any(not isinstance(q, Fraction) or not 0 <= q <= 1 for q in qualities)
            or not isinstance(calibration_rate, Fraction) or not 0 <= calibration_rate <= 1):
        raise GraderError('invalid trusted scoring aggregate')
    maximum, mean = max(qualities), _research_score.fixed_mean(qualities)
    # Keep the historic approach diagnostic/audit coordinate, not its maximum bonus.
    approach = (maximum + mean) / 2
    return _research_score.construction_pool(qualities), approach, maximum, mean


def rational_json(value):
    return {'numerator': value.numerator, 'denominator': value.denominator}


class SubmissionError(ValueError):
    pass


def _open_submission_path(path, flags, *, dir_fd):
    """Classify only known path-opening errors as invalid solver input."""
    try:
        return os.open(path, flags, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP,
                         errno.EACCES, errno.EPERM, errno.ENXIO):
            # ENXIO is Linux's open rejection of a submitted Unix socket.
            raise SubmissionError('missing, linked or unreadable submission') from exc
        raise


def read_regular(path, limit: int = MAX_FILE_BYTES) -> bytes:
    """Open every path component without following links; reject FIFO/device files."""
    path = Path(os.path.abspath(path))
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            nxt = _open_submission_path(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        inp = _open_submission_path(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            st = os.fstat(inp)
            if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
                raise SubmissionError('expected a bounded regular file')
            data = bytearray()
            while len(data) <= limit:
                block = os.read(inp, min(65536, limit + 1 - len(data)))
                if not block:
                    break
                data.extend(block)
            if len(data) > limit:
                raise SubmissionError('file too large')
            return bytes(data)
        finally:
            os.close(inp)
    finally:
        os.close(fd)


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise SubmissionError('duplicate JSON key')
        result[key] = value
    return result


def reject_constant(_):
    raise SubmissionError('non-finite JSON number')


def parse_bytes(raw: bytes) -> dict:
    if len(raw) > MAX_FILE_BYTES:
        raise SubmissionError('file too large')
    try:
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object,
                         parse_constant=reject_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise SubmissionError('malformed JSON') from exc
    if (type(doc) is not dict or set(doc) - {'factorisations', 'comment'}
            or 'factorisations' not in doc):
        raise SubmissionError('expected factorisations and optional comment')
    if type(doc['factorisations']) is not list:
        raise SubmissionError('factorisations must be a list')
    # Truncate rather than reject, matching the per-cell rule: a 25th candidate must not
    # void the valid certificates sitting in the first 24.
    doc['factorisations'] = doc['factorisations'][:MAX_CANDIDATES]
    if 'comment' in doc and (type(doc['comment']) is not str or len(doc['comment']) > 2000):
        raise SubmissionError('comment must be a string of at most 2000 characters')
    return doc


def decode_factors(factors, order: int) -> list[tuple[int, ...]]:
    """order-1 lists of order/2 disjoint pairs -> mate arrays.

    Being a 1-factorisation is a FORMAT requirement, not a defect: a list of matchings
    that misses an edge of K_order is not a 1-factorisation at all, so it is rejected
    rather than scored.  Otherwise a submission could drop the awkward edges and farm
    the continuous term.
    """
    if type(factors) is not list or len(factors) != order - 1:
        raise SubmissionError('factors must be a list of order-1 factors')
    mates = []
    for factor in factors:
        if type(factor) is not list or len(factor) != order // 2:
            raise SubmissionError('each factor must list order/2 pairs')
        mate = [-1] * order
        for pair in factor:
            if type(pair) is not list or len(pair) != 2:
                raise SubmissionError('each pair must be a list of two vertices')
            u, v = pair
            for x in (u, v):
                if type(x) is not int or type(x) is bool or not 0 <= x < order:
                    raise SubmissionError('vertices must be integers in [0, order)')
            if u == v:
                raise SubmissionError('a pair must join two distinct vertices')
            if mate[u] != -1 or mate[v] != -1:
                raise SubmissionError('a factor must be a matching')
            mate[u] = v
            mate[v] = u
        if any(x == -1 for x in mate):
            raise SubmissionError('each factor must be a PERFECT matching')
        mates.append(tuple(mate))
    seen = set()
    for mate in mates:
        for v in range(order):
            if v < mate[v]:
                edge = (v, mate[v])
                if edge in seen:
                    raise SubmissionError('an edge is covered twice')
                seen.add(edge)
    if len(seen) != order * (order - 1) // 2:
        raise SubmissionError('the factors do not cover every edge of K_order')
    return mates


def cycles_in_union(a: tuple[int, ...], b: tuple[int, ...], order: int) -> int:
    """Number of cycles of the 2-regular graph a u b, by alternating traversal."""
    seen = bytearray(order)
    total = 0
    for start in range(order):
        if seen[start]:
            continue
        total += 1
        v, use_a = start, True
        while not seen[v]:
            seen[v] = 1
            v = a[v] if use_a else b[v]
            use_a = not use_a
    return total


def defect_of(mates: list[tuple[int, ...]], order: int) -> int:
    """Exact integer distance from perfection; 0 iff this is a perfect 1-factorisation.

    sum over unordered pairs {i,j} of (cycles(F_i u F_j) - 1).  Every term is >= 0: the
    union of two distinct perfect matchings covers all order vertices with even cycles,
    so the count is >= 1, and it is exactly 1 iff the union is a Hamiltonian cycle.
    """
    total = 0
    count = len(mates)
    for i in range(count):
        fi = mates[i]
        for j in range(i + 1, count):
            total += cycles_in_union(fi, mates[j], order) - 1
    return total


def defect_via_union_find(mates: list[tuple[int, ...]], order: int) -> int:
    """Independent recomputation: component counting, no alternating walk.

    A 2-regular graph's cycles are exactly its connected components, so counting
    components with a disjoint-set forest must agree with the traversal above.  Only ever
    called on a candidate the fast path called perfect, to make a silent bug loud.
    """
    total = 0
    count = len(mates)
    for i in range(count):
        for j in range(i + 1, count):
            parent = list(range(order))

            def find(x: int) -> int:
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x

            components = order
            for mate in (mates[i], mates[j]):
                for v in range(order):
                    ra, rb = find(v), find(mate[v])
                    if ra != rb:
                        parent[rb] = ra
                        components -= 1
            total += components - 1
    return total


def grade(doc: dict):
    reference_floors.cache_clear()
    reference_floors()
    solved: set[int] = set()
    counts: collections.Counter = collections.Counter()
    best: dict[int, int] = {}
    candidates = []
    inconsistent = False
    for index, item in enumerate(doc['factorisations']):
        rec = {'index': index, 'accepted': False}
        try:
            # The first-two window is by recognizable listed integer ORDER name,
            # including entries whose remaining field schema is malformed.
            named_order = item.get('order') if type(item) is dict else None
            if type(named_order) is int and named_order in TARGETS:
                counts[named_order] += 1
                if counts[named_order] > MAX_PER_TARGET:
                    raise SubmissionError('more than two candidates for this order')
            if type(item) is not dict or set(item) != {'order', 'factors'}:
                raise SubmissionError('candidate requires exactly order and factors')
            order = item['order']
            if type(order) is not int or type(order) is bool:
                raise SubmissionError('order must be an integer')
            if order not in TARGETS:
                raise SubmissionError('unlisted order')
            mates = decode_factors(item['factors'], order)
            defect = defect_of(mates, order)
            if type(defect) is not int or defect < 0:
                raise GraderError('trusted exact defect kernel returned an invalid value')
            rec.update(target=order, defect=defect, accepted=defect == 0)
            if defect == 0:
                if defect_via_union_find(mates, order) != 0:
                    inconsistent = True
                    rec['accepted'] = False
                    rec['error'] = 'independent exact check disagrees'
                else:
                    solved.add(order)
            if rec['accepted'] or defect > 0:
                best[order] = min(best.get(order, defect), defect)
        except SubmissionError as exc:
            rec['error'] = str(exc)
        candidates.append(rec)

    core = solved.intersection(CORE_SET)
    crown = solved.intersection(CROWN_SET)
    calibration = solved.intersection(CALIBRATION_SET)

    diagnostics = {}
    for order in CORE + CROWN:
        upper = worst_defect(order)
        defect = best.get(order, upper)
        diagnostics[str(order)] = {
            'defect': defect, 'upper_bound': upper, 'supplied': order in best,
            'random_baseline': float(random_defect(order)),
            'reference_defect': float(reference_defect(order)),
            'reference_rational': rational_json(reference_defect(order)),
            'normalized_defect': min(1.0, defect / upper),
            'progress': float(progress_score(order, best.get(order))),
            'progress_rational': rational_json(progress_score(order, best.get(order))),
        }
    per_core = [progress_score(order, best.get(order)) for order in CORE]
    per_open = per_core + [progress_score(order, best.get(order)) for order in CROWN]
    calib_rate = Fraction(len(calibration), len(CALIBRATION)) if CALIBRATION else Fraction(0)
    reward_exact, approach, max_open, mean_open = portfolio_reward(
        per_open, calib_rate, len(core), bool(crown))
    reward = float(reward_exact)
    max_progress = max(per_core, default=Fraction(0))
    mean_progress = sum(per_core, Fraction(0)) / len(per_core) if per_core else Fraction(0)

    # Fail-safe: start from "needs review" and only clear it when every condition for
    # clearing has been checked explicitly.
    audit_required = 1
    audit_decision_error = None
    # Keep the previous reference arm in the union. A reward calibration must
    # not clear review merely because some calibration cells were omitted.
    legacy_near = CALIB_ALLOWANCE * calib_rate + (1 - CALIB_ALLOWANCE * calib_rate) * approach
    legacy_reward = Fraction(1) if crown else max(legacy_near,
        min(CORE_CAP, CORE_BASE + CORE_STEP * (len(core) - 1)) if core else Fraction(0))
    try:
        if (type(LEGACY_AUDIT_REWARD) not in (int, float)
                or not math.isfinite(LEGACY_AUDIT_REWARD)
                or not CALIB_ALLOWANCE <= LEGACY_AUDIT_REWARD <= 1):
            raise ValueError('legacy reference reward anchor unavailable')
        if (audit_clearable(float(CALIB_ALLOWANCE * calib_rate + NEAR_ALLOWANCE * approach),
                            core, crown, inconsistent, float(max_open))
                and float(legacy_reward) <= LEGACY_AUDIT_REWARD):
            audit_required = 0
    except Exception as exc:
        # Only the non-scoring review decision is unavailable. Preserve the score
        # already computed and leave it flagged; mathematical/grader faults elsewhere
        # still propagate and produce an infrastructure error through test.sh.
        audit_decision_error = type(exc).__name__

    metrics = {
        'reward': reward,
        'core_solved': len(core), 'core_total': len(CORE),
        'crown_solved': len(crown), 'crown_total': len(CROWN),
        'crown_k64': int(64 in crown),
        'calibration_solved': len(calibration), 'calibration_total': len(CALIBRATION),
        'calibration_rate': float(calib_rate),
        'approach': float(approach),
        'research_exact_fraction': float(Fraction(len(core)+len(crown), len(CORE)+len(CROWN))),
        'max_core_progress': float(max_progress), 'mean_core_progress': float(mean_progress),
        'max_open_progress': float(max_open), 'mean_open_progress': float(mean_open),
        'core_cells_attempted': sum(1 for order in CORE if order in best),
        'open_cells_attempted': sum(1 for order in CORE + CROWN if order in best),
        'rank_score': len(core) + float(approach),
        'audit_required': audit_required,
        'grader_failed': int(inconsistent),
    }
    details = {
        'schema_version': 2, 'scoring_version': SCORING_VERSION,
        'reward_rational': rational_json(reward_exact),
        'approach_rational': rational_json(approach),
        'reference_floor_sha256': REFERENCE_FLOOR_SHA256,
        'legacy_audit_reward_rational': rational_json(legacy_reward),
        'solved_core': sorted(core),
        'solved_crown': sorted(crown),
        'solved_calibration': sorted(calibration),
        'independent_check_disagreed': int(inconsistent),
        'diagnostics': diagnostics, 'candidates': candidates,
    }
    if audit_decision_error:
        details['audit_decision_error'] = audit_decision_error
    return metrics, details


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('submission')
    parser.add_argument('--reward-out', required=True)
    parser.add_argument('--details-out', required=True)
    args = parser.parse_args()
    try:
        submission_error = None
        raw = None
        try:
            raw = read_regular(args.submission)
            doc = parse_bytes(raw)
        except SubmissionError as exc:
            doc = {'factorisations': []}
            submission_error = str(exc)
        metrics, details = grade(doc)
        if raw is not None:
            details['submission_sha256'] = hashlib.sha256(raw).hexdigest()
        if submission_error:
            details['submission_error'] = submission_error
    except GraderError as exc:
        metrics = {'reward': 0, 'audit_required': 1, 'grader_failed': 1}
        details = {'schema_version': 2, 'scoring_version': SCORING_VERSION,
                   'internal_error': str(exc)}
        Path(args.details_out).write_text(json.dumps(_research_score.stamp(details)) + '\n')
        Path(args.reward_out).write_text(json.dumps(metrics) + '\n')
        raise
    # Operational faults are deliberately not converted into ordinary wrong answers:
    # anything other than SubmissionError propagates and errors the trial.
    Path(args.details_out).write_text(json.dumps(_research_score.stamp(details), indent=2, allow_nan=False) + '\n')
    Path(args.reward_out).write_text(json.dumps(metrics, allow_nan=False) + '\n')


if __name__ == '__main__':
    main()
