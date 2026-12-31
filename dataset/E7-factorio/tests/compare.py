"""JSON structural equality: object order ignored; finite number values compared exactly."""
import math

def equal(actual,expected):
 if isinstance(expected,bool) or expected is None:return type(actual) is type(expected) and actual==expected
 if type(expected) in (int,float):
  return type(actual) in (int,float) and math.isfinite(actual) and actual==expected
 if isinstance(expected,str):return isinstance(actual,str) and actual==expected
 if isinstance(expected,list):return isinstance(actual,list) and len(actual)==len(expected) and all(equal(a,b) for a,b in zip(actual,expected))
 if isinstance(expected,dict):return isinstance(actual,dict) and actual.keys()==expected.keys() and all(equal(actual[k],v) for k,v in expected.items())
 return False
