import json,tempfile,shutil
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
from adapter import capture
from contract import validate
CONFIG=json.loads((Path(__file__).parent/'config.json').read_text())
class Handler(BaseHTTPRequestHandler):
 def reply(self,status,value):
  payload=json.dumps(value,allow_nan=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
 def do_GET(self):
  if self.path!='/health':return self.reply(404,{'error':'unknown endpoint'})
  return self.reply(200,{'game':CONFIG['game'],'version':CONFIG['version'],'ready':True})
 def do_POST(self):
  if self.path!='/simulate':return self.reply(404,{'error':'unknown endpoint'})
  try:
   length=int(self.headers.get('Content-Length','0'))
   if not 0<length<=65536:return self.reply(413,{'error':'request size'})
   self.connection.settimeout(180)
   c=validate(json.loads(self.rfile.read(length)),CONFIG['game'])
  except (ValueError,KeyError,TypeError,OverflowError):return self.reply(400,{'error':'invalid scene'})
  root=Path(tempfile.mkdtemp(prefix='ma-reference-'))
  try:
   rows=capture([c],root/'run','/opt/original/bin/x64/factorio')
   self.reply(200,rows[0])
  except Exception:
   self.reply(422,{'error':'original engine rejected scene or capture failed'})
  finally:shutil.rmtree(root,ignore_errors=True)
HTTPServer(('0.0.0.0',8081),Handler).serve_forever()
