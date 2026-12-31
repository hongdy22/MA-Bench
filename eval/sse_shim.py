#!/usr/bin/env python3
"""Local relay that normalises an Anthropic-compatible gateway's streaming responses.

Some gateways emit every server-sent event twice and omit fields the Messages API always
sends (e.g. `content_block_start` for a text block without `"text": ""`). Claude Code rejects
such streams ("The response stream was malformed") and retries forever. This relay forwards
each request unchanged to the upstream base URL and, on the way back, drops an event that
repeats the previous one verbatim and fills the missing fields with their spec defaults.
Non-streaming responses pass through untouched.

  sse_shim.py UPSTREAM_BASE_URL [--bind 127.0.0.1] [--port 18765]

eval/run.sh --sse-shim starts it on the Docker bridge so agent containers can reach it.
"""
import argparse
import http.server
import json
import socketserver
import urllib.error
import urllib.request

UPSTREAM = ""
HOP = {"host", "content-length", "accept-encoding", "connection"}


def normalise(ev):
    t = ev.get("type")
    if t == "message_start":
        m = ev.get("message", {})
        m.setdefault("stop_reason", None)
        m.setdefault("stop_sequence", None)
        u = m.setdefault("usage", {})
        u.setdefault("input_tokens", 0)
        u.setdefault("output_tokens", 0)
    elif t == "content_block_start":
        b = ev.get("content_block", {})
        if b.get("type") == "text":
            b.setdefault("text", "")
        elif b.get("type") == "thinking":
            b.setdefault("thinking", "")
            b.setdefault("signature", "")
        elif b.get("type") == "tool_use":
            b.setdefault("input", {})
    elif t == "message_delta":
        ev.setdefault("delta", {}).setdefault("stop_sequence", None)
    return ev


class Relay(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _forward(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        req = urllib.request.Request(UPSTREAM + self.path, data=body or None,
                                     headers=headers, method=self.command)
        try:
            resp = urllib.request.urlopen(req, timeout=900)
        except urllib.error.HTTPError as e:
            resp = e
        ctype = resp.headers.get("Content-Type", "")
        self.send_response(resp.status)
        if "event-stream" not in ctype:
            data = resp.read()
            self.send_header("Content-Type", ctype or "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        pending, last = [], None
        for raw in resp:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line:
                pending.append(line)
                continue
            if not pending:
                continue
            event, pending = pending, []
            key = "\n".join(event)
            if key == last:            # duplicated event: drop
                continue
            last = key
            out = []
            for l in event:
                if l.startswith("data: "):
                    try:
                        l = "data: " + json.dumps(normalise(json.loads(l[6:])), ensure_ascii=False)
                    except ValueError:
                        pass
                out.append(l)
            self.wfile.write(("\n".join(out) + "\n\n").encode())
            self.wfile.flush()

    do_POST = do_GET = _forward


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    global UPSTREAM
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("upstream")
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18765)
    a = ap.parse_args()
    UPSTREAM = a.upstream.rstrip("/")
    Server((a.bind, a.port), Relay).serve_forever()


if __name__ == "__main__":
    main()
