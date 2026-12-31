"""Deliberately partial session authentication; no project or compiler behavior."""
import json,os
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
F=json.load(open('/opt/benchmark/fixture.json'))
class Handler(BaseHTTPRequestHandler):
 def reply(self,status,data=b'',headers=None):
  self.send_response(status)
  for key,value in (headers or {}).items():self.send_header(key,value)
  self.end_headers();self.wfile.write(data)
 def do_GET(self):
  if self.path=='/login':return self.reply(200,b'<meta name="ol-csrfToken" content="calibration-token">')
  if self.path=='/project':
   if self.headers.get('Cookie')=='session=calibration':return self.reply(200,b'<meta name="ol-csrfToken" content="calibration-token">')
   return self.reply(302,headers={'Location':'/login'})
  self.reply(404)
 def do_POST(self):
  if self.path!='/login':return self.reply(501)
  body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
  valid=any(body.get('email')==a['email'] and body.get('password')==a['password'] for a in F.values())
  if valid:return self.reply(200,b'{"redir":"/project"}',{'Content-Type':'application/json','Set-Cookie':'session=calibration; Path=/'})
  self.reply(401,b'{}')
ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),Handler).serve_forever()
