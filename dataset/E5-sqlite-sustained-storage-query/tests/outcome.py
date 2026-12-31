import sys,pathlib,json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from host import write
from runtime_privacy import protect_logs
from accounting import summarize
p=pathlib.Path('/logs/verifier');protect_logs(p)
if sys.argv[1]=='start':
 for name in ['reward.txt','reward.json','summary.json','results.jsonl','acceptance.json','run-status.json']:(p/name).unlink(missing_ok=True)
else:
 code=int(sys.argv[2]);error=None
 try:
  if code:raise ValueError('verifier infrastructure failure or interruption: exit '+str(code))
  records=[json.loads(l) for l in (p/'results.jsonl').read_text().splitlines()];actual=summarize(records);summary=json.loads((p/'summary.json').read_text())
  if any(summary[k]!=v for k,v in actual.items()):raise ValueError('incomplete or inconsistent accounting')
  if float((p/'reward.txt').read_text())!=actual['reward']:raise ValueError('reward mismatch')
  if summary['audit_pending'] is not True or summary['accepted'] is not False:raise ValueError('source review marker missing')
  metrics={'reward':actual['reward'],'measurement_valid':1,'grader_failed':0,'audit_required':1,'audit_pending':1,'accepted':0,'eligible_partial_result':0}
 except (ValueError,KeyError,TypeError,OSError) as e:
  error=str(e);(p/'reward.txt').unlink(missing_ok=True);metrics={'measurement_valid':0,'grader_failed':1,'audit_required':1,'audit_pending':1,'accepted':0,'eligible_partial_result':0}
 write(p/'reward.json',metrics);write(p/'run-status.json',{'metrics':metrics,'error':error,'verifier_exit':code,'complete_measurement':error is None})
 raise SystemExit(0 if error is None else 2)
