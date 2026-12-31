#!/usr/bin/env python3
"""Host-side HTTP proxy that sends Debian/Ubuntu apt traffic to a mirror; everything else passes.

Used only by eval/prewarm.sh while pre-building task images, through Docker's
predefined `http_proxy` build argument. Docker does not include the predefined proxy
arguments in the build-cache key, so the layers built here are reused verbatim when harbor
later builds the same Dockerfiles without any proxy: the dataset itself never names a mirror.

Only plain-HTTP requests are rewritten (apt's default transport). HTTPS `CONNECT` tunnels are
passed through unchanged, so pip and other TLS traffic go to their usual hosts.
"""
import argparse
import base64
import http.client
import http.server
import os
import select
import socket
import socketserver
import urllib.parse
import urllib.request

# Hosts whose path layout (/debian, /debian-security, /ubuntu) mirrors keep verbatim.
REWRITE = ("deb.debian.org", "security.debian.org", "archive.ubuntu.com", "security.ubuntu.com")


class Handler(http.server.BaseHTTPRequestHandler):
    mirror = ""
    upstream_proxy = None
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet; apt makes many requests
        pass

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        host = url.hostname or ""
        path = url.path
        if self.mirror and any(host == h or host.endswith("." + h) for h in REWRITE):
            target = self.mirror + path + ("?" + url.query if url.query else "")
        else:
            target = self.path
        try:
            req = urllib.request.Request(target, headers={"User-Agent": self.headers.get("User-Agent", "apt")})
            with urllib.request.urlopen(req, timeout=120) as r:
                body = r.read()
                self.send_response(r.status)
                for k in ("Content-Type", "Last-Modified", "ETag"):
                    if r.headers.get(k):
                        self.send_header(k, r.headers[k])
        except urllib.error.HTTPError as e:
            body = b""
            self.send_response(e.code)
        except Exception:
            body = b""
            self.send_response(502)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = do_GET

    def do_CONNECT(self):  # TLS passthrough
        host, _, port = self.path.partition(":")
        try:
            if self.upstream_proxy:
                proxy = urllib.parse.urlsplit(self.upstream_proxy)
                connection_type = http.client.HTTPSConnection if proxy.scheme == 'https' else http.client.HTTPConnection
                connection = connection_type(proxy.hostname, proxy.port, timeout=30)
                headers = {}
                if proxy.username is not None:
                    credentials = urllib.parse.unquote(proxy.username) + ':' + urllib.parse.unquote(proxy.password or '')
                    headers['Proxy-Authorization'] = 'Basic ' + base64.b64encode(credentials.encode()).decode()
                connection.set_tunnel(host, int(port or 443), headers=headers)
                connection.connect()
                upstream = connection.sock
            else:
                upstream = socket.create_connection((host, int(port or 443)), timeout=30)
        except (OSError, http.client.HTTPException):
            self.send_error(502)
            return
        self.send_response(200, "Connection established")
        self.end_headers()
        conns = [self.connection, upstream]
        while True:
            r, _, x = select.select(conns, [], conns, 60)
            if x or not r:
                break
            for s in r:
                data = s.recv(65536)
                if not data:
                    upstream.close()
                    return
                (upstream if s is self.connection else self.connection).sendall(data)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=3142)
    ap.add_argument("--mirror", default="", help="mirror base URL (http); empty disables rewriting")
    ap.add_argument("--upstream-proxy-env", help="Host environment variable for CONNECT proxy; credentials stay on host")
    a = ap.parse_args()
    Handler.mirror = a.mirror.rstrip("/")
    if a.upstream_proxy_env:
        Handler.upstream_proxy = os.environ[a.upstream_proxy_env]
        if urllib.parse.urlsplit(Handler.upstream_proxy).scheme not in ('http', 'https'):
            ap.error('upstream proxy must use HTTP or HTTPS')
    Server((a.bind, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
