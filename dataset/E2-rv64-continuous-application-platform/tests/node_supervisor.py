"""Keep a node namespace alive while its management process is restarted."""
import ctypes,json,os,pathlib,signal,subprocess,sys
ctypes.CDLL(None).prctl(4,0,0,0,0)
proc=None
counter=0
for line in sys.stdin:
    try:
        msg=json.loads(line)
        if msg['op']=='start':
            if proc is not None and proc.poll() is None:raise RuntimeError('already running')
            counter+=1
            log=open('/control/service-'+str(counter)+'.log','ab',buffering=0)
            proc=subprocess.Popen(['/build/service','--state','/state','--socket','/control/libvirt-sock'],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
            answer={'pid':proc.pid}
        elif msg['op']=='stop':
            proc.send_signal(signal.SIGTERM);proc.wait(timeout=15);answer={'exit':proc.returncode}
        elif msg['op']=='kill':
            proc.kill();proc.wait(timeout=15);answer={'exit':proc.returncode}
        elif msg['op']=='status':answer={'pid':proc.pid if proc else None,'exit':proc.poll() if proc else None}
        else:raise RuntimeError('unknown operation')
        print(json.dumps({'return':answer}),flush=True)
    except BaseException as exc:print(json.dumps({'error':repr(exc)}),flush=True)
