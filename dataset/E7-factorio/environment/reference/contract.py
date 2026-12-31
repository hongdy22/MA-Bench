"""Bounded public scene contract. No arbitrary commands, code, or paths."""
import math,re
TOKEN=re.compile(r'^[a-z0-9_.:-]+(?:\[[a-z0-9_=,]+\])?$')
def integer(x,lo,hi):
 if type(x) is not int or not lo<=x<=hi:raise ValueError('integer out of range')
def token(x):
 if not isinstance(x,str) or len(x)>120 or not TOKEN.fullmatch(x):raise ValueError('invalid identifier')
def validate(c,game='factorio'):
 if game!='factorio':raise ValueError('unsupported game')
 if not isinstance(c,dict):raise ValueError('scene must be object')
 token(c['id']);integer(c.get('seed',1234),0,2147483647)
 checkpoints=c['checkpoints']
 if not isinstance(checkpoints,list) or not 1<=len(checkpoints)<=16:raise ValueError('checkpoints')
 for t in checkpoints:integer(t,1,1000)
 if checkpoints!=sorted(set(checkpoints)):raise ValueError('checkpoints must be unique and ordered')
 actions=c['actions']
 if not isinstance(actions,list) or len(actions)>64:raise ValueError('actions')
 def pos(x,n):
  if not isinstance(x,list) or len(x)!=n:raise ValueError('position')
  for v in x:
   if type(v) not in (int,float) or not math.isfinite(v):raise ValueError('position')
  if any(abs(v)>16 for v in x):raise ValueError('scene bounds')
 integer(c['duration'],1,1000)
 if c['duration']!=checkpoints[-1]:raise ValueError('duration')
 entities=c['entities']
 if not isinstance(entities,list) or not 1<=len(entities)<=64:raise ValueError('entities')
 ids=set()
 for e in entities:
  token(e['id']);token(e['name']);pos(e['position'],2)
  if e['id'] in ids:raise ValueError('duplicate entity')
  ids.add(e['id']);integer(e.get('direction',0),0,15)
  if 'recipe' in e:token(e['recipe'])
 for a in actions:
  integer(a['tick'],0,c['duration'])
  if a['id'] not in ids:raise ValueError('entity reference')
  kind=a['type']
  if kind in ('insert','remove'):
   token(a['item']);integer(a['count'],1 if kind=='insert' else 0,1000)
  elif kind=='belt_insert':
   token(a['item']);integer(a['line'],1,8)
   if type(a['position']) not in (int,float) or not 0<=a['position']<=1:raise ValueError('belt position')
  elif kind=='damage':integer(a['amount'],1,1000);token(a.get('damage_type','physical'))
  elif kind=='active':
   if type(a['value']) is not bool:raise ValueError('active')
  elif kind=='rotate':integer(a['direction'],0,15)
  elif kind=='recipe':token(a['recipe'])
  elif kind!='destroy':raise ValueError('action')
 return c
