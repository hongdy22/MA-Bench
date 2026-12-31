"""Common public-behavior driver. No database/source access during grading."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
FIXTURE = json.loads((ROOT / 'fixture.json').read_text())


class BaseSuite:
    def __init__(self, base, output, run_id, restart=None):
        self.base = base.rstrip('/')
        self.output = Path(output); self.output.mkdir(parents=True, exist_ok=True)
        self.run_id, self.restart = run_id, restart
        self.current = 'setup'
        self.trace = []
        self.sessions = {}

    def session(self, actor='owner'):
        if actor not in self.sessions:
            s = requests.Session(); s.trust_env = False
            self.sessions[actor] = s
        return self.sessions[actor]

    def label(self, prefix='case'):
        return prefix + '-' + hashlib.sha256((self.run_id + self.current).encode()).hexdigest()[:16]

    def request(self, method, path, actor='owner', expected=(200,), **kwargs):
        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('Expected same-origin absolute path')
        response = self.session(actor).request(method, self.base + path,
                        timeout=kwargs.pop('timeout', 30), allow_redirects=False,
                        stream=True, **kwargs)
        chunks=[]; size=0
        try:
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > 16 * 1024**2:
                    raise ValueError('Response exceeds 16 MiB')
                chunks.append(chunk)
            response._content=b''.join(chunks); response._content_consumed=True
        finally:
            response.close()
        self.trace.append({'case':self.current,'method':method,'path':path,'actor':actor,
                           'status':response.status_code,'bytes':size,
                           'sha256':hashlib.sha256(response.content).hexdigest()})
        assert response.status_code in expected, f'{method} {path}: {response.status_code}; {response.text[:200]}'
        return response

    def browser(self, kind, **params):
        if getattr(self,'browser_check',None):
            return self.browser_check(kind, **params)
        # Only maintainer reference validation uses this path; the verifier
        # delegates the browser to its dedicated unprivileged supervisor service.
        browser_output=self.output/'browser'
        browser_output.mkdir(parents=True,exist_ok=True)
        result=subprocess.run([sys.executable,str(ROOT/'browser_cases.py')],
            input=json.dumps({'base':self.base,'kind':kind,'params':params,
                              'output':str(browser_output),'case':self.current}),
            text=True,env={**os.environ,'AUTHORING_REFERENCE':'1'},timeout=150)
        assert result.returncode==0, 'Browser assertion failed'

    def run(self):
        results=[]
        # verify.py sets the deadline so the budget ends in a score, not a kill; cases it leaves
        # unrun fail with the denominator unchanged. One browser probe is bounded by 150 s.
        deadline=float(os.environ.get('BENCH_VERIFIER_DEADLINE') or 'inf')
        with (self.output/'cases.jsonl').open('w') as journal:
            for case in self.cases:
                self.current=case['id']; start=time.monotonic()
                if time.time()+180>deadline:
                    row={'case':case['id'],'passed':False,'not_run':True,'error':'NotRun: verifier budget exhausted'}
                else:
                    try:
                        getattr(self,case['kind'])(**case.get('params',{}))
                        row={'case':case['id'],'passed':True}
                    except (ImportError, FileNotFoundError, PermissionError) as exc:
                        raise RuntimeError("Trusted suite dependency failed") from exc
                    except Exception as exc:
                        row={'case':case['id'],'passed':False,'error':f'{type(exc).__name__}: {exc}'}
                row['family']=case['family'];row['seconds']=round(time.monotonic()-start,3)
                results.append(row)
                if getattr(self, 'progress', None): self.progress(case['id'])
                encoded=json.dumps(row)
                journal.write(encoded+'\n');journal.flush()
                print(encoded,flush=True)
        (self.output/'cases.json').write_text(json.dumps(results,indent=2))
        (self.output/'trace.json').write_text(json.dumps(self.trace,indent=2))
        return results


def cli(Suite):
    parser=argparse.ArgumentParser()
    parser.add_argument('--base-url',required=True);parser.add_argument('--output',required=True)
    parser.add_argument('--run-id',required=True);parser.add_argument('--cases',nargs='*')
    parser.add_argument('--case-prefix');parser.add_argument('--shard')
    parser.add_argument('--restart-dir')
    args=parser.parse_args()
    def restart():
        if not args.restart_dir:
            raise RuntimeError('A real restart callback is required')
        directory=Path(args.restart_dir); directory.mkdir(parents=True,exist_ok=True)
        (directory/'ack').unlink(missing_ok=True);(directory/'request').write_text('restart')
        deadline=time.monotonic()+300
        while not (directory/'ack').exists():
            if time.monotonic()>deadline: raise TimeoutError('Reference restart not acknowledged')
            time.sleep(.5)
    s=Suite(args.base_url,args.output,args.run_id,restart)
    if args.case_prefix:
        s.cases=[case for case in s.cases if case['id'].startswith(args.case_prefix)]
        assert s.cases,'Case prefix matched no cases'
    if args.shard:
        index,total=(int(part) for part in args.shard.split('/'))
        assert 0<=index<total
        s.cases=[case for position,case in enumerate(s.cases) if position%total==index]
        assert s.cases,'Shard matched no cases'
    if args.cases:
        selected=set(args.cases);s.cases=[c for c in s.cases if c['id'] in selected]
        assert len(s.cases)==len(selected)
    rows=s.run()
    raise SystemExit(0 if all(r['passed'] for r in rows) else 1)
