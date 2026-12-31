"""Atomic class portfolio; exact independent kernels and fail-safe trusted inputs."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from safe_input import SubmissionError, load_certificate
import verify_point_certificate as rational
import verify_point_sage as native
from sage.all import QQ, NumberField, PolynomialRing, EllipticCurve

HERE = Path(__file__).resolve().parent
POOL_SHA256 = 'c8078d25d4f9de0f8f67429583629e8b60e0fead7c46587a2946586a0139204a'
CALIBRATION_SHA256 = '4069180b3df16b90a927e67f6628632fa33c2122e19604aa9363caccba5e16d8'
SCORE_VERSION = '2026-10-29-research-v3'
AUDIT_COUNT = 6
CLASS_COUNT = 101
RESEARCH_COUNT = 100
# Complete baseline certificates; not human or free.
BASELINE_RESEARCH_COUNT = 47

class GraderFault(RuntimeError):
    pass

# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def reward_from_counts(research, calibration):
    """Research v3; reference and below-reference anchors remain authoritative."""
    if (type(research) is not int or not 0 <= research <= RESEARCH_COUNT
            or type(calibration) is not int or not 0 <= calibration <= 1):
        raise GraderFault('invalid exact portfolio aggregate')
    return _research_score.baseline_count(research, BASELINE_RESEARCH_COUNT, RESEARCH_COUNT)

def trusted_inputs():
    combined = {'targets':{}}
    try:
        for name, expected, size in [('source_pool.json',POOL_SHA256,100),
                                     ('calibration_input.json',CALIBRATION_SHA256,1)]:
            raw = (HERE/name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected:
                raise GraderFault('trusted source digest mismatch')
            data = json.loads(raw)
            targets = data['targets']
            if type(targets) is not dict or len(targets) != size:
                raise GraderFault('trusted source cardinality mismatch')
            for label, target in targets.items():
                if type(label) is not str or label in combined['targets']:
                    raise GraderFault('trusted class label collision')
                poly, ainvs = target['field_poly'], target['ainvs']
                if (type(poly) is not list or len(poly)!=3 or poly[-1]!=1
                        or any(type(x) is not int for x in poly) or poly[1]**2-4*poly[0]>=0):
                    raise GraderFault('trusted field is not imaginary quadratic')
                K = NumberField(PolynomialRing(QQ,'t')(poly),'a')
                if type(ainvs) is not list or len(ainvs)!=5:
                    raise GraderFault('trusted curve shape')
                values=[]
                for pair in ainvs:
                    if type(pair) is not list or len(pair)!=2:
                        raise GraderFault('trusted field coordinates')
                    values.append(K(QQ(pair[0])+QQ(pair[1])*K.gen()))
                E = EllipticCurve(K,values)
                if E.discriminant()==0:
                    raise GraderFault('trusted singular curve')
                combined['targets'][label]=target
        if len(combined['targets']) != CLASS_COUNT:
            raise GraderFault('trusted portfolio denominator mismatch')
        calibration = set(data['targets'])
        return combined, calibration
    except GraderFault:
        raise
    except Exception as exc:
        raise GraderFault('trusted source load or exact curve validation failed') from exc

def dual_verify(targets, certificate):
    outcomes=[]
    for kernel in (rational,native):
        try:
            outcomes.append((True,kernel.verify(targets,certificate)))
        except (ValueError,TypeError,ZeroDivisionError) as exc:
            outcomes.append((False,str(exc)))
        except Exception as exc:
            raise GraderFault('independent kernel operational failure') from exc
    if outcomes[0][0] != outcomes[1][0]:
        raise GraderFault('independent kernels disagree on validity')
    if not outcomes[0][0]:
        raise SubmissionError('invalid exact point or non-torsion certificate')
    if outcomes[0][1] != outcomes[1][1]:
        raise GraderFault('independent kernels disagree on exact result')
    return outcomes[0][1]

def verify_portfolio(data, targets, calibration):
    if type(data) is not dict or set(data)!= {'certificates'}:
        raise SubmissionError('expected certificates portfolio')
    entries=data['certificates']
    if type(entries) is not list or len(entries)>CLASS_COUNT:
        raise SubmissionError('portfolio bound exceeded')
    seen=set()
    checked=[]
    for certificate in entries:
        if type(certificate) is not dict or type(certificate.get('label')) is not str:
            raise SubmissionError('invalid portfolio certificate')
        label=certificate['label']
        if label in seen:
            raise SubmissionError('duplicate class is not a portfolio union')
        seen.add(label)
        checked.append(dual_verify(targets,certificate))
    c=len(seen & calibration)
    s=len(seen-calibration)
    return s,c,checked

def grade(path):
    result={'reward':0.0,'audit_required':1,'valid':0,'grader_failed':0,
            'score_version':SCORE_VERSION,'research_count':0,'calibration_count':0,
            'score_numerator':0,'score_denominator':CLASS_COUNT,'solved':0,
            'reward_numerator':0,'reward_denominator':1}
    # Trusted input is checked even for missing/invalid submissions.
    targets, calibration=trusted_inputs()
    try:
        data,raw=load_certificate(path)
        s,c,checked=verify_portfolio(data,targets,calibration)
    except SubmissionError as exc:
        result['submission_error']=str(exc)
        return result
    count=s+c
    q=Fraction(count,CLASS_COUNT)
    calibrated=reward_from_counts(s,c)
    result.update(reward=float(calibrated),valid=1,research_count=s,calibration_count=c,
                  reward_numerator=calibrated.numerator,reward_denominator=calibrated.denominator,
                  score_numerator=q.numerator,score_denominator=q.denominator,
                  solved=int(count==CLASS_COUNT),audit_required=int(AUDIT_COUNT is None or count>AUDIT_COUNT),
                  sha256=hashlib.sha256(raw).hexdigest(),checked=checked)
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('certificate')
    parser.add_argument('--reward-out',required=True)
    parser.add_argument('--details-out',required=True)
    args=parser.parse_args()
    details,reward=Path(args.details_out),Path(args.reward_out)
    details.parent.mkdir(parents=True,exist_ok=True)
    reward.parent.mkdir(parents=True,exist_ok=True)
    reward.unlink(missing_ok=True)
    reward.with_name('reward.txt').unlink(missing_ok=True)
    failed=None
    try:
        result=grade(args.certificate)
    except Exception as exc:
        # This payload marks infrastructure failure and CLI exits nonzero.
        failed=exc
        result={'reward':0.0,'audit_required':1,'valid':0,'grader_failed':1,
                'score_version':SCORE_VERSION,'grader_error':repr(exc)}
    details.write_text(json.dumps(result,sort_keys=True)+'\n')
    if failed is not None:
        # Harbor ignores the test command's exit status if a reward file exists.
        # Faults retain diagnostic details only, so Harbor cannot consume a zero.
        raise failed
    numeric={key:value for key,value in result.items() if type(value) in (int,float)}
    payload=json.dumps(numeric,sort_keys=True,allow_nan=False)+'\n'
    temporary=reward.with_name(reward.name+'.tmp')
    temporary.write_text(payload)
    # Final operation: a partially written payload is never a Harbor reward file.
    temporary.replace(reward)

if __name__=='__main__':
    main()
