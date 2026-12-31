#!/usr/bin/env python3
"""Annotate each harbor trial with any network access its agent attempted.

This script scans Claude Code stream logs to record, per trial, what external hosts or
URLs the agent (main agent and subagents alike) attempted to fetch. It does not judge; it
provides structured evidence for human review of flagged trials or non-isolated local runs.

Usage:
    egress_scan.py JOB_DIR [JOB_DIR ...] [--csv OUT.csv] [--json OUT.json] [--clean-list OUT.txt]

Read from agent/claude-code.txt (Claude Code's stream-json, subagent events included):
  - web tools: every WebFetch (URL) and WebSearch (query) call;
  - shell commands: curl, wget, git clone/fetch/pull/ls-remote/submodule from a remote host,
    pip/uv/conda/npm/yarn/pnpm/cargo/go/gem installs, apt/apt-get, and any http(s)/ftp URL
    with a non-local host;
  - written files (Write/Edit/NotebookEdit): code that opens an http(s) URL with a non-local host.

Columns: egress (0/1), web_tool_calls, shell_hits, code_hits, hosts (sorted, ';'-separated),
first examples. A trial with no stream is reported as egress "?" (cannot tell).
--clean-list writes the ids of flagged trials (audit_required=1) whose scan found nothing, as
candidates for the human --cleared list of aggregate_results.py; it does not clear anything.
"""
import argparse
import csv
import json
import os
import re
import sys
from urllib.parse import urlsplit

from reward_contract import normalize

LOCAL_HOSTS = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[?::1\]?|host\.docker\.internal"
                         r"|reference|original|main|db|redis|mongo|gateway|[a-z0-9_-]+)$")
URL = re.compile(r"\b(?:https?|ftp)://[^\s'\"<>()\\`]+", re.I)
SHELL = [
    ("download", re.compile(r"(?:^|[\s;&|(`])(?:curl|wget|aria2c|axel)\b")),
    # only with a remote host: tasks run git against local repositories during normal work
    ("git_remote", re.compile(r"\bgit\s+(?:clone|fetch|pull|ls-remote|submodule\s+update)\b"
                              r"[^;&|\n]*(?:://[^/\s]+\.[a-z]{2,}|git@[^:\s]+\.[a-z]{2,}:)", re.I)),
    ("package", re.compile(r"\b(?:pip3?|python3?\s+-m\s+pip|uv\s+pip|uv\s+add|conda|mamba|npm|yarn|pnpm"
                           r"|cargo|gem)\s+(?:install|add|fetch)\b|\bgo\s+(?:get|install|mod\s+download)\b")),
    ("apt", re.compile(r"\bapt(?:-get)?\s+(?:install|update|source|download)\b")),
]
CODE_FETCH = re.compile(r"urlopen|urlretrieve|requests\.(?:get|post)|httpx\.|http\.client|urllib3"
                        r"|aiohttp|subprocess.*\b(?:curl|wget)\b|socket\.create_connection")


def _host(url):
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _external(url):
    h = _host(url)
    return bool(h) and not LOCAL_HOSTS.match(h)


def scan_stream(path):
    out = {"web": [], "shell": [], "code": [], "hosts": set()}
    for line in open(path, errors="replace"):
        if '"tool_use"' not in line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") != "assistant":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if block.get("type") != "tool_use":
                continue
            name, inp = block.get("name"), block.get("input") or {}
            if name == "WebFetch":
                url = str(inp.get("url", ""))
                out["web"].append(f"WebFetch {url}")
                if _host(url):
                    out["hosts"].add(_host(url))
            elif name == "WebSearch":
                out["web"].append(f"WebSearch {inp.get('query', '')}")
            elif name == "Bash":
                cmd = str(inp.get("command", ""))
                urls = [u for u in URL.findall(cmd) if _external(u)]
                kinds = [k for k, rx in SHELL if rx.search(cmd)]
                if urls or kinds:
                    out["shell"].append(f"[{','.join(kinds) or 'url'}] {cmd[:200]}")
                    out["hosts"].update(_host(u) for u in urls)
            elif name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
                text = " ".join(str(inp.get(k, "")) for k in ("content", "new_string", "new_source"))
                urls = [u for u in URL.findall(text) if _external(u)]
                if urls and CODE_FETCH.search(text):
                    out["code"].append(f"{inp.get('file_path') or inp.get('notebook_path')}: {urls[0]}")
                    out["hosts"].update(_host(u) for u in urls)
    return out


def _flagged(trial):
    for rel in ("verifier/reward.json", "verifier/reward.txt"):
        p = os.path.join(trial, rel)
        if rel.endswith(".json") and os.path.isfile(p):
            try:
                return normalize(json.load(open(p)))["audit_required"]
            except ValueError:
                return 1
    return 1


def trials(job):
    for name in sorted(os.listdir(job)):
        t = os.path.join(job, name)
        if os.path.isfile(os.path.join(t, "result.json")) and os.path.isfile(os.path.join(t, "config.json")):
            yield t


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jobs", nargs="+")
    ap.add_argument("--csv")
    ap.add_argument("--json")
    ap.add_argument("--clean-list")
    a = ap.parse_args(argv)
    rows = []
    for job in a.jobs:
        for t in trials(job):
            stream = os.path.join(t, "agent", "claude-code.txt")
            row = {"trial": os.path.relpath(t), "task": os.path.basename(t).split("__")[0],
                   "audit_required": _flagged(t)}
            if not os.path.isfile(stream):
                row.update(egress="?", web_tool_calls="", shell_hits="", code_hits="", hosts="", examples="")
            else:
                s = scan_stream(stream)
                hit = s["web"] or s["shell"] or s["code"]
                row.update(egress=int(bool(hit)), web_tool_calls=len(s["web"]), shell_hits=len(s["shell"]),
                           code_hits=len(s["code"]), hosts=";".join(sorted(s["hosts"])),
                           examples=" | ".join((s["web"] + s["shell"] + s["code"])[:3]))
            rows.append(row)
    for r in rows:
        print(f"{r['egress']!s:2} audit={r['audit_required']} web={r['web_tool_calls']!s:>3} "
              f"shell={r['shell_hits']!s:>3} code={r['code_hits']!s:>3}  {r['trial']}  {r['hosts'][:120]}")
    if a.csv and rows:
        with open(a.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1)
    if a.clean_list:
        with open(a.clean_list, "w", encoding="utf-8") as fh:
            fh.write("# flagged trials whose egress scan found nothing (candidates; a human still decides)\n")
            for r in rows:
                if r["audit_required"] and r["egress"] == 0:
                    fh.write(f"{r['trial']}   # egress_scan: no network access found\n")
    n = sum(1 for r in rows if r["egress"] == 1)
    print(f"\n{len(rows)} trials, {n} with network access, "
          f"{sum(1 for r in rows if r['egress'] == '?')} without a stream", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
