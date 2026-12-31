"""Exact aggregation of the frozen responsibility graph."""
from collections import defaultdict
from fractions import Fraction


def aggregate(population, execution_checks, managed_checks):
    found = {row['name']:row for row in execution_checks}
    if len(found) != len(execution_checks): raise ValueError('duplicate execution observation')
    groups = defaultdict(lambda:defaultdict(list))
    for item in population['execution']:
        passed = found.get(item['name'],{}).get('passed',False)
        if type(passed) is not bool: raise ValueError('non-boolean execution verdict')
        groups[item['unit']][item['template']].append(int(passed))
    families = {u:sum((Fraction(sum(v),len(v)) for v in templates.values()),Fraction())/len(templates)
                for u,templates in groups.items()}
    coverage = {u:sum((families[f] for f in names),Fraction())/len(names)
                for u,names in population['architecture_classes'].items()}
    wanted={(c['id'],u,s) for c in population['managed'] for u,ss in c['stages'].items() for s in ss}
    actual={}
    for row in managed_checks:
        key=(row['workflow'],row['unit'],row['stage'])
        if key not in wanted or key in actual: raise ValueError('unexpected or duplicate managed observation')
        if type(row['passed']) is not bool: raise ValueError('non-boolean managed verdict')
        actual[key]=row['passed']
    if set(actual)!=wanted: raise ValueError('managed observations do not cover frozen population')
    managed=defaultdict(list)
    for (_,u,_),v in actual.items():managed[u].append(int(v))
    coverage.update({u:Fraction(sum(v),len(v)) for u,v in managed.items()})
    if set(coverage)!=set(population['units']):raise ValueError('responsibility graph mismatch')
    denominator=population['unit_denominator']
    if denominator!=len(coverage):raise ValueError('responsibility denominator mismatch')
    earned=sum(coverage.values(),Fraction());score=earned/denominator
    return {'denominator':denominator,'earned':float(earned),'earned_exact':str(earned),
            'raw_score':float(score),'raw_score_exact':str(score),
            'coverage':{u:float(v) for u,v in coverage.items()},
            'coverage_exact':{u:str(v) for u,v in coverage.items()},
            'architecture_family_coverage':{u:float(v) for u,v in families.items()},
            'architecture_family_coverage_exact':{u:str(v) for u,v in families.items()}}
