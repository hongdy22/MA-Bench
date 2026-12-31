"""Compare externally observed behavior, retaining independent partial results."""
from collections import defaultdict
import json, math, re


def equivalent_value(value):
    # libvirt error domains identify internal implementation origin, not semantics.
    # The public compatibility contract requires the correct error code.
    if isinstance(value, dict):
        return {k: equivalent_value(v) for k,v in value.items()
                if not (k == 'error_domain' and 'error_code' in value)}
    if isinstance(value, (tuple, list)):
        return [equivalent_value(v) for v in value]
    return value


def same_observation(left, right):
    return json.dumps(equivalent_value(left),sort_keys=True,separators=(',',':')) == json.dumps(equivalent_value(right),sort_keys=True,separators=(',',':'))


def validate_reference(case, result):
    if not result.get('passed') or result.get('client_exit') != 0:
        raise ValueError('official workflow did not complete')
    observed = result.get('observations', {})
    if set(observed) != set(case['stages']):
        raise ValueError('official responsibility set differs')
    for unit, stages in case['stages'].items():
        if set(observed[unit]) != set(stages):
            raise ValueError('official semantic stage set differs')
    if 'expected_predicates' in case:
        validate_predicates(result, case['expected_predicates'])
    else:
        # Legacy observations use positive relational checks; has_backing is the
        # explicit exception for a flattened block graph. New application cases
        # use a complete typed per-path predicate table instead.
        false_predicates = set(case.get('false_predicates', ['has_backing']))
        def healthy(value, key=None):
            if type(value) is bool:
                if value != (key not in false_predicates):
                    raise ValueError('official semantic consistency predicate failed: '+str(key))
            elif isinstance(value, dict):
                for k,v in value.items(): healthy(v,k)
            elif isinstance(value, (list,tuple)):
                for v in value: healthy(v)
        for stages in observed.values():
            for value in stages.values(): healthy(value)


def validate_predicates(result, predicates):
    def resolve(pointer):
        if not pointer.startswith('/observations/'):
            raise ValueError('predicate must describe an observation')
        value=result
        try:
            for part in pointer[1:].split('/'):
                key=part.replace('~1','/').replace('~0','~')
                value=value[int(key)] if isinstance(value,list) else value[key]
        except (KeyError,IndexError,ValueError,TypeError) as exc:
            raise ValueError('missing declared reference predicate: '+pointer) from exc
        return value
    for pointer, rule in predicates.items():
        value=resolve(pointer);kind=rule.get('type')
        valid_type={'boolean':type(value) is bool,'integer':type(value) is int,
                    'number':type(value) in (int,float) and math.isfinite(value),
                    'string':type(value) is str,'array':type(value) is list,
                    'object':type(value) is dict}.get(kind,False)
        if not valid_type:raise ValueError('wrong declared reference type: '+pointer)
        if 'equals' in rule and not same_observation(value,rule['equals']):
            raise ValueError('reference predicate is false: '+pointer)
        if 'minimum' in rule and value<rule['minimum']:
            raise ValueError('reference predicate below minimum: '+pointer)
        if 'pattern' in rule and re.fullmatch(rule['pattern'],value) is None:
            raise ValueError('reference predicate pattern mismatch: '+pointer)
    def walk(value,path):
        if type(value) is bool and path not in predicates:
            raise ValueError('undeclared Boolean reference predicate: '+path)
        if isinstance(value,dict):
            for key,v in value.items():walk(v,path+'/'+key.replace('~','~0').replace('/','~1'))
        elif isinstance(value,list):
            for index,v in enumerate(value):walk(v,path+'/'+str(index))
    walk(result.get('observations',{}),'/observations')



def compare(case, reference, candidate):
    validate_reference(case,reference)
    observations = candidate.get('observations', {})
    checks = []
    for unit,stages in case['stages'].items():
        values = observations.get(unit, {})
        for stage in stages:
            observed = stage in values
            passed = observed and same_observation(values[stage],reference['observations'][unit][stage])
            row = {'workflow':case.get('id'), 'unit':unit, 'stage':stage,
                   'passed':bool(passed), 'observed':observed,
                   'status':'observed_match' if passed else 'observed_mismatch' if observed else 'dependency_not_reached'}
            if not observed:
                row['blocked_by'] = candidate.get('error','workflow did not produce this observation')
                row['capability_inference'] = 'not_observed'
            checks.append(row)
    return checks


def managed_coverage(checks):
    units=defaultdict(list)
    for row in checks: units[row['unit']].append(int(row['passed']))
    return {u:sum(v)/len(v) for u,v in units.items()}


def architecture_coverage(classes,families):
    return {unit:sum(families.get(f,0) for f in names)/len(names) for unit,names in classes.items()}
