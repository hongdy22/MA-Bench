"""harbor's claude-code agent, installed from a host-side cache instead of the network.

Everything except `install` is harbor's own ClaudeCode (kwargs, prompt templates, trajectory
conversion, logs). `install` copies a pre-downloaded Claude Code binary for the pinned
`version` into the container (~/.local/bin/claude), so trials do not depend on the download
service and skip the apt step for node/npm/curl. Fill the cache once with
`eval/fetch_cc.sh <version>`; the cache root is $MA_BENCH_CC_CACHE (default
~/cc-cache), laid out as <root>/<version>/<platform>/claude with the release manifest.
If the version is unset or not cached, it falls back to harbor's normal network install.

Use with: harbor run --agent-import-path claude_code_offline:ClaudeCodeOffline ...
(eval/run.sh does this and puts this directory on PYTHONPATH).

`install` also writes /usr/local/bin/ma-bench-memlimit, unused unless the agent environment sets
CLAUDE_CODE_SHELL_PREFIX to it (eval/run.sh --cmd-mem-limit). It runs each shell command under a
per-process address-space limit, so a program that outgrows memory fails by itself instead of
reaching the container limit, where a cluster that kills the whole container on OOM would take
the agent down with it. The limit is per process: several large processes together can still
reach the container limit.

`run` sends the user message built by user_message.py (instruction, run note, arm suffix).
"""
import base64
import os
from pathlib import Path

from harbor.agents.installed.claude_code import ClaudeCode, ClaudeCodeOptions

from user_message import UserMessageOptions, compose

_REMOTE_TMP = "/tmp/claude-code-offline.bin"
_DETECT_PLATFORM = (
    'case "$(uname -m)" in x86_64|amd64) a=x64;; arm64|aarch64) a=arm64;; *) a=unknown;; esac; '
    'if [ -f /lib/libc.musl-x86_64.so.1 ] || [ -f /lib/libc.musl-aarch64.so.1 ] '
    '|| ldd /bin/ls 2>&1 | grep -q musl; then echo "linux-$a-musl"; else echo "linux-$a"; fi'
)
# Claude Code calls the prefix as `<prefix> '<command>'`; the limit comes from the agent env.
MEMLIMIT_PATH = "/usr/local/bin/ma-bench-memlimit"
_MEMLIMIT_SCRIPT = """#!/bin/bash
[ -n "$MA_BENCH_CMD_MEM_LIMIT_KB" ] && ulimit -v "$MA_BENCH_CMD_MEM_LIMIT_KB"
exec /bin/bash -c "$1"
"""


class ClaudeCodeOfflineOptions(ClaudeCodeOptions, UserMessageOptions):
    pass


class ClaudeCodeOffline(ClaudeCode):
    options_model = ClaudeCodeOfflineOptions
    options: ClaudeCodeOfflineOptions

    @staticmethod
    def name() -> str:
        return "claude-code"

    def _cache_root(self) -> Path:
        return Path(os.environ.get("MA_BENCH_CC_CACHE", Path.home() / "cc-cache")).expanduser()

    async def install(self, environment) -> None:
        script = base64.b64encode(_MEMLIMIT_SCRIPT.encode()).decode()
        await self.exec_as_root(
            environment, f"echo {script} | base64 -d > {MEMLIMIT_PATH} && chmod 755 {MEMLIMIT_PATH}"
        )
        if await self._installed_claude_satisfies_version(environment):
            return
        if not self._version:
            self.logger.info("no Claude Code version pinned; using harbor's network install")
            return await super().install(environment)
        result = await environment.exec(command=_DETECT_PLATFORM)
        platform = (result.stdout or "").strip()
        binary = self._cache_root() / self._version / platform / "claude"
        if not binary.is_file():
            self.logger.warning(f"{binary} not cached; falling back to the network install")
            return await super().install(environment)
        await environment.upload_file(binary, _REMOTE_TMP)
        await self.exec_as_root(environment, f"chmod 755 {_REMOTE_TMP}")
        await self.exec_as_agent(
            environment,
            command=(
                "set -euo pipefail; mkdir -p \"$HOME/.local/bin\" && "
                f"cp {_REMOTE_TMP} \"$HOME/.local/bin/claude\" && "
                "echo 'export PATH=\"$HOME/.local/bin:$PATH\"' >> ~/.bashrc && "
                'export PATH="$HOME/.local/bin:$PATH" && claude --version'
            ),
        )
        await self.exec_as_root(environment, f"rm -f {_REMOTE_TMP}")

    async def run(self, instruction: str, environment, context) -> None:
        instruction = compose(instruction, self.options, environment, self.logs_dir.parent)
        return await super().run(instruction, environment, context)
