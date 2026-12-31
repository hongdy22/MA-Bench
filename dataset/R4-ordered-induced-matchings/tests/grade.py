"""Frozen finite certificate problems. Scores never enter an agent image."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import combinations
import json
from math import comb
from pathlib import Path
import sys

# Python's isolated mode intentionally omits the script directory. Import only
# the baked trusted helper, never a submission-side module from the working dir.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from secure_io import SubmissionError, GraderFault, load_submission, atomic_json


def require(condition, message):
    if not condition:
        raise SubmissionError(message)


def integer(value, lo, hi):
    require(type(value) is int and lo <= value <= hi, 'integer domain')
    return value


def ordered_matchings(parts, n, r):
    require(type(parts) is list and 0 < len(parts) <= n*(n-1)//(2*r), 'matching count')
    suffix, adjacency = set(), [0] * n
    for part in reversed(parts):
        require(type(part) is list and len(part) == r, 'part shape')
        endpoints, edges = set(), set()
        for edge in part:
            require(type(edge) is list and len(edge) == 2, 'edge shape')
            a, b = sorted(integer(v, 0, n-1) for v in edge)
            require(a != b and a not in endpoints and b not in endpoints, 'matching endpoints')
            endpoints.update((a,b)); edges.add((a,b))
        require(not edges.intersection(suffix), 'reused edge')
        suffix.update(edges)
        for a,b in edges:
            adjacency[a] |= 1 << b
            adjacency[b] |= 1 << a
        induced = {(a,b) for a,b in combinations(sorted(endpoints),2) if (a,b) in suffix}
        mask = sum(1 << a for a in endpoints)
        bit_edges = {(a,b) for a in endpoints for b in endpoints if a < b and adjacency[a] & mask & (1 << b)}
        if induced != bit_edges:
            raise GraderFault('set and bitset kernels disagree')
        require(induced == edges, 'matching not induced in suffix')
    return len(parts)


def geometric_codes(supports, side, k, lam):
    normalized_shapes = comb(side*side, lam+1) - 2*comb(side*(side-1), lam+1) + comb((side-1)**2, lam+1)
    maximum = normalized_shapes // comb(k, lam+1)
    require(type(supports) is list and 0 < len(supports) <= maximum, 'support count')
    lex_shapes, corner_shapes = set(), set()
    parsed = []
    for support in supports:
        require(type(support) is list and len(support) == k, 'support size')
        points = []
        for point in support:
            require(type(point) is list and len(point) == 2, 'point shape')
            points.append(tuple(integer(v,0,side-1) for v in point))
        require(len(set(points)) == k, 'duplicate cell')
        points.sort()
        parsed.append(points)
        for subset in combinations(points,lam+1):
            ox,oy = subset[0]
            lex = tuple((x-ox,y-oy) for x,y in subset)
            cx,cy = min(x for x,y in subset), min(y for x,y in subset)
            corner = tuple((x-cx,y-cy) for x,y in subset)
            first, second = lex in lex_shapes, corner in corner_shapes
            if first != second:
                raise GraderFault('translation shape kernels disagree')
            require(not first, 'translated subsets overlap beyond lambda')
            lex_shapes.add(lex); corner_shapes.add(corner)
    # Definition-based independent full translation enumeration for small controls.
    if len(parsed) <= 12:
        for i,a in enumerate(parsed):
            for j in range(i,len(parsed)):
                b = parsed[j]
                counts = Counter((x-u,y-v) for x,y in a for u,v in b)
                require(all(count <= lam or (i == j and shift == (0,0))
                            for shift,count in counts.items()), 'definition-based translation overlap')
    return len(supports)


# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def component(value, floor, ceiling):
    """Research v3; reference and below-reference anchors remain authoritative."""
    return _research_score.baseline_count(value, floor, ceiling)


def load_registry(path):
    try:
        value = json.loads(Path(path).read_text())
        assert value['kind'] in ('ordered-matchings', 'geometric-codes')
        assert value['version'] == '2026-10-13-baseline-relative-v3'
        assert value['reference_reward'] == '3889771/24174000'
        assert value['baseline_provenance'] == 'certified-baseline'
        assert value['baseline_certificate_sha256'] == 'ed26205ef78010dced39e72c90e600e598e935126d2f365304e83af2c5d6698d'
        assert len(value['research']) > 0
        keys = [tuple(item['parameters']) for item in value['research']]
        assert [(item['parameters'], item['floor'], item['cheap_floor']) for item in value['research']] == [
            ([24,3],60,38), ([32,4],68,39), ([48,6],79,43)]
        assert len(set(keys)) == len(keys)
        for item in value['research']:
            assert type(item['floor']) is int and 0 < item['floor'] < item['ceiling']
            p = item['parameters']
            if value['kind'] == 'ordered-matchings':
                n,r = p
                # Every vertex in a complete-graph peeling keeps degree at least 2r-2.
                assert item['ceiling'] == n*(n-2*r+1)//(2*r)
            else:
                n,k,lam = p
                assert item['ceiling'] == (comb(n*n,lam+1)-2*comb(n*(n-1),lam+1)+comb((n-1)**2,lam+1))//comb(k,lam+1)
        assert tuple(value['calibration']['parameters']) not in keys
        return value
    except Exception as exc:
        raise GraderFault('invalid trusted registry') from exc


def grade(value, registry):
    require(type(value) is dict and set(value) == {'entries'}, 'portfolio schema')
    require(type(value['entries']) is list and len(value['entries']) <= 3*(len(registry['research'])+1), 'entry count')
    research = {tuple(item['parameters']):item for item in registry['research']}
    cal = tuple(registry['calibration']['parameters'])
    best, attempts = {}, Counter()
    for entry in value['entries']:
        require(type(entry) is dict, 'entry object')
        if registry['kind'] == 'ordered-matchings':
            require(set(entry) == {'n','r','parts'}, 'entry fields')
            key = (integer(entry['n'],2,256),integer(entry['r'],2,128))
            require(key in research or key == cal, 'unknown target')
            metric = ordered_matchings(entry['parts'],*key)
        else:
            require(set(entry) == {'n','k','lambda','supports'}, 'entry fields')
            key = (integer(entry['n'],2,64),integer(entry['k'],2,64),integer(entry['lambda'],1,4))
            require(key in research or key == cal, 'unknown target')
            metric = geometric_codes(entry['supports'],*key)
        attempts[key] += 1
        require(attempts[key] <= 3, 'too many entries for target')
        best[key] = max(metric,best.get(key,0))
    calibrated = int(best.get(cal,0) >= registry['calibration']['minimum'])
    progress = _research_score.fixed_mean(component(best.get(key,0),item['floor'],item['ceiling']) for key,item in research.items())
    reward = progress  # calibration is a diagnostic, not research progress
    verdict = {'reward':float(reward),'valid':int(bool(value['entries'])),
               'calibration_exact':calibrated,'audit_required':1,
               'grader_failed':0,'internal_error':0}
    details = {'metric_by_target':{','.join(map(str,key)):v for key,v in best.items()},
               'reward_fraction':str(reward),'curve_version':_research_score.VERSION,'baseline_registry_version':registry['version']}
    return verdict,details


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('submission')
    ap.add_argument('--reward-out',required=True)
    ap.add_argument('--details-out',required=True)
    args = ap.parse_args()
    reward_path = Path(args.reward_out)
    reward_path.unlink(missing_ok=True)
    try:
        registry = load_registry(Path(__file__).with_name('frozen.json'))
        try:
            verdict,details = grade(load_submission(args.submission,limit=1048576),registry)
        except (SubmissionError,TypeError,KeyError,IndexError,OverflowError) as exc:
            verdict = {'reward':0.0,'valid':0,'calibration_exact':0,'audit_required':1,'grader_failed':0,'internal_error':0}
            details = {'submission_error':str(exc)}
        atomic_json(args.details_out,_research_score.stamp(details))
        atomic_json(args.reward_out,verdict)
        return 0
    except Exception as exc:
        try:
            atomic_json(args.details_out,_research_score.stamp({'grader_error':type(exc).__name__,'audit_required':1}))
        except Exception:
            pass
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
