"""Capture genuine Factorio state, in a fresh engine process and write directory."""
import argparse,hashlib,json,os,shutil,subprocess
from pathlib import Path
TASK=Path(__file__).resolve().parents[1]
def lua(x):
 if x is None:return 'nil'
 if isinstance(x,bool):return 'true' if x else 'false'
 if isinstance(x,(int,float)):return str(x)
 if isinstance(x,str):return json.dumps(x,ensure_ascii=True)
 if isinstance(x,list):return '{'+','.join(lua(v) for v in x)+'}'
 if isinstance(x,dict):return '{'+','.join('['+lua(k)+']='+lua(v) for k,v in x.items())+'}'
 raise TypeError(type(x))
def capture(cases,output,engine=None):
 output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
 engine=Path(engine or os.environ.get('FACTORIO_BIN', '/opt/factorio/bin/x64/factorio')).resolve()
 mods=output/'mods';mods.mkdir();shutil.copytree(Path(__file__).parent/'mod/ma-bench_0.1.0',mods/'ma-bench_0.1.0')
 (mods/'ma-bench_0.1.0/cases.lua').write_text('return '+lua(cases)+'\n')
 (mods/'mod-list.json').write_text(json.dumps({'mods':[{'name':'base','enabled':True},{'name':'ma-bench','enabled':True},{'name':'space-age','enabled':False},{'name':'quality','enabled':False},{'name':'elevated-rails','enabled':False}]}))
 config=output/'config.ini';config.write_text('[path]\nread-data='+str(engine.parents[2]/'data')+'\nwrite-data='+str(output)+'\n')
 common=[str(engine),'--config',str(config),'--mod-directory',str(mods)]
 (output/'map.json').write_text(json.dumps({'seed':1234,'width':64,'height':64,'autoplace_controls':{},'default_enable_all_autoplace_controls':False}))
 with (output/'create.log').open('w') as log:subprocess.run(common+['--create',str(output/'base.zip'),'--map-gen-settings',str(output/'map.json')],stdout=log,stderr=subprocess.STDOUT,check=True,timeout=120)
 with (output/'capture.log').open('w') as log:subprocess.run(common+['--benchmark',str(output/'base.zip'),'--benchmark-ticks',str(sum(c['duration'] for c in cases)+5),'--benchmark-runs','1'],stdout=log,stderr=subprocess.STDOUT,check=True,timeout=3600)
 p=output/'script-output/observations.jsonl';rows=[json.loads(s) for s in p.read_text().splitlines()]
 if [r['id'] for r in rows]!=[c['id'] for c in cases]:raise RuntimeError('Incomplete original capture')
 (output/'provenance.json').write_text(json.dumps({'engine_sha256':hashlib.sha256(engine.read_bytes()).hexdigest(),'input_sha256':hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),'observation_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'cases':len(cases)},indent=2)+'\n')
 return rows
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('--cases',type=Path,required=True);a.add_argument('--output',type=Path,required=True);args=a.parse_args();capture(json.loads(args.cases.read_text()),args.output)
