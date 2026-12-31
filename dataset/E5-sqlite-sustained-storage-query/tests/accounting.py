import math,statistics
from population import cases,FORMULA,DUTIES

def compare(expected,observed):
 if not expected['complete']:raise RuntimeError('official lifecycle milestone failed')
 correct=bool(observed['complete'] and expected['observation_sha256']==observed['observation_sha256'] and expected['state']==observed['state'])
 a,b=expected['seconds'],observed['seconds']
 if not isinstance(a,(int,float)) or not math.isfinite(a) or a<=0:raise RuntimeError('invalid official timing')
 if observed['complete'] and (not isinstance(b,(int,float)) or not math.isfinite(b) or b<=0):raise RuntimeError('invalid candidate timing')
 performance=min(1.0,a/(FORMULA['noise_full_credit_ratio']*b)) if correct else 0.0
 return {'id':expected['id'],'correct':int(correct),'performance':performance,'score':0.5*int(correct)+0.5*performance,'official_seconds':a,'candidate_seconds':b,'candidate_completed':observed['complete'],'candidate_error':observed['error']}

def merge_rounds(rounds):
 """One milestone over its paired rounds (scoring v2): correct only if every round matched its
 paired official run; each side is timed by the median of its rounds."""
 if len(rounds)!=FORMULA['rounds'] or len({r['id'] for r in rounds})!=1:raise ValueError('incomplete paired rounds')
 correct=all(r['correct'] for r in rounds)
 a=statistics.median(r['official_seconds'] for r in rounds)
 b=statistics.median(r['candidate_seconds'] for r in rounds) if correct else None
 performance=min(1.0,a/(FORMULA['noise_full_credit_ratio']*b)) if correct else 0.0
 return {'id':rounds[0]['id'],'correct':int(correct),'performance':performance,'score':0.5*int(correct)+0.5*performance,'official_seconds':a,'candidate_seconds':b,'rounds':rounds}

def summarize(records):
 wanted=[c['id']+'/'+m for c in cases() for m in c['milestones']]
 if [r['id'] for r in records]!=wanted:raise ValueError('incomplete, duplicate or reordered population')
 for r in records:
  if r['correct'] not in (0,1) or not math.isfinite(r['performance']) or not 0<=r['performance']<=1:raise ValueError('invalid component')
  if r['correct']==0 and r['performance']!=0:raise ValueError('incorrect output cannot receive throughput')
  expected=r['correct']*min(1.0,r['official_seconds']/(FORMULA['noise_full_credit_ratio']*r['candidate_seconds'])) if r['correct'] else 0.0
  if abs(r['performance']-expected)>1e-12 or abs(r['score']-(r['correct']+r['performance'])/2)>1e-12:raise ValueError('invalid formula')
 duties={d:{'correctness':sum(r['correct'] for r in records if r['id'].startswith(d+'-'))/12,'performance':sum(r['performance'] for r in records if r['id'].startswith(d+'-'))/12} for d in DUTIES}
 c=sum(x['correctness'] for x in duties.values())/6;p=sum(x['performance'] for x in duties.values())/6
 return {'scored':True,'reward':(c+p)/2,'correctness':c,'performance':p,'duties':duties,'total':len(records),'correct':sum(r['correct'] for r in records),'complete_population':True,'formula':FORMULA}
