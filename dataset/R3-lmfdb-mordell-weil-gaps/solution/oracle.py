"""Fixed source-free Sage grid oracle; neither grader nor witness data imported."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import time
from sage.all import QQ, ZZ, GF, NumberField, PolynomialRing, EllipticCurve, prime_range
from sage.env import SAGE_VERSION

GRID = [0] + [x for n in range(1, 13) for x in (n, -n)]
PRIMES = [int(p) for p in prime_range(3, 998)]

def coefficients(z):
    values = list(z)
    return [str(values[i]) if i < len(values) else '0' for i in range(2)]

def conflict(reductions):
    relevant = {r['p'] for r in reductions}
    for r in reductions:
        relevant.update(int(p) for p, _ in ZZ(r['order']).factor(proof=True))
    return any(len({int(ZZ(r['order']).valuation(ell)) for r in reductions
                    if r['p'] != ell}) > 1 for ell in sorted(relevant))

def reductions_for(modulus, ainvs, x, y):
    out = []
    coords = [list(z) + [QQ(0)] * (2-len(list(z))) for z in [*ainvs,x,y]]
    for p in PRIMES:
        finite = GF(p)
        roots = sorted(int(r) for r in modulus.change_ring(finite).roots(multiplicities=False))
        for root in roots:
            if any(q.denominator() % p == 0 for pair in coords for q in pair):
                continue
            values = [finite(pair[0]) + finite(root)*finite(pair[1]) for pair in coords]
            try:
                E = EllipticCurve(finite, values[:5])
                if E.discriminant() == 0:
                    continue
                order = int(E(values[5:]).order())
            except ArithmeticError:
                continue
            out.append({'p':p, 'root':root, 'order':order})
            if len(out) >= 2 and conflict(out):
                return out
            if len(out) == 16:
                return None
    return None

def search(job):
    label, target, deadline = job
    started = time.monotonic()
    R = PolynomialRing(QQ, 't')
    modulus = R(target['field_poly'])
    K = NumberField(modulus, 'a')
    a = K.gen()
    ainvs = [QQ(pair[0]) + QQ(pair[1])*a for pair in target['ainvs']]
    E = EllipticCurve(K, ainvs)
    a1,a2,a3,a4,a6 = ainvs
    visited = 0
    for d in range(1, 5):
        for u in GRID:
            for v in GRID:
                if time.monotonic() >= deadline:
                    return {'label':label, 'status':'budget', 'visited':visited}
                visited += 1
                x = (u+v*a)/QQ(d*d)
                linear = a1*x+a3
                disc = linear**2+4*(x**3+a2*x*x+a4*x+a6)
                if not disc.is_square():
                    continue
                square = disc.sqrt()
                ys = sorted(set([(-linear+square)/2, (-linear-square)/2]),
                            key=lambda z:tuple(QQ(q) for q in coefficients(z)))
                for y in ys:
                    E([x,y])
                    reductions = reductions_for(modulus, ainvs, x, y)
                    if reductions is not None:
                        return {'label':label, 'status':'found', 'visited':visited,
                                'seconds':time.monotonic()-started,
                                'certificate':{'label':label, 'point':{'x':coefficients(x), 'y':coefficients(y)},
                                               'reductions':reductions}}
    return {'label':label, 'status':'exhausted', 'visited':visited,
            'seconds':time.monotonic()-started}

def write_json(path, value):
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value, sort_keys=True)+'\n')
    os.replace(temp, path)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--pool', default='/app/pool.json')
    p.add_argument('--calibration', default='/app/calibration.json')
    p.add_argument('--output', default='/app/submission.json')
    p.add_argument('--report', default='/app/oracle-report.json')
    args = p.parse_args()
    if SAGE_VERSION != '10.9':
        raise RuntimeError('pinned Sage10.9 required')
    targets = json.loads(Path(args.pool).read_text())['targets']
    targets.update(json.loads(Path(args.calibration).read_text())['targets'])
    ordered = sorted(targets, key=lambda label:hashlib.sha256(label.encode()).hexdigest())
    start = time.monotonic()
    deadline = start+600
    results = {}
    output, report = Path(args.output), Path(args.report)
    write_json(output, {'certificates':[]})
    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as workers:
        futures = {workers.submit(search, (label, targets[label], deadline)):label for label in ordered}
        for future in concurrent.futures.as_completed(futures):
            label = futures[future]
            results[label] = future.result()  # Errors are operational, never model-zero.
            certificates = [results[key]['certificate'] for key in ordered
                            if key in results and results[key]['status']=='found']
            write_json(output, {'certificates':certificates})
            write_json(report, {'sage_version':SAGE_VERSION, 'elapsed':time.monotonic()-start,
                               'completed':len(results), 'found':len(certificates), 'results':results})
    print(json.dumps({'completed':len(results), 'found':len(certificates), 'elapsed':time.monotonic()-start}))

if __name__ == '__main__':
    main()
