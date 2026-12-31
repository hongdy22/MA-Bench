"""harbor's codex agent, installed from a host-side cache instead of the network.

Everything except `install`, `run` and the provider block is harbor's own Codex (kwargs, prompt
templates, ATIF conversion, logs). `install` copies the pre-downloaded static `codex`,
`codex-code-mode-host` and `rg` binaries for the pinned `version` into /usr/local/bin, so trials
need neither node/npm nor egress (task `main` containers have none). Fill the cache once with
`eval/fetch_codex.sh <version>`; the cache root is $MA_BENCH_CODEX_CACHE (default
~/codex-cache), laid out as <root>/<version>/linux-x64/<tool>. If the version is unset or not
cached, it falls back to harbor's network install.

With OPENAI_BASE_URL set, the run talks to that base URL through a custom provider pinned to the
HTTP Responses API (wire_api=responses, no websocket transport), so a plain HTTP relay such as
the in-sandbox model gateway is enough.

`run` sends the user message built by user_message.py (instruction, run note, arm suffix).

Use with: harbor run --agent-import-path codex_offline:CodexOffline ...
(eval/run.sh --agent codex does this and puts this directory on PYTHONPATH).
"""
import os
from pathlib import Path
from typing import Any

from harbor.agents.installed.codex import Codex, CodexOptions

from user_message import UserMessageOptions, compose

_REMOTE_TMP = "/tmp/codex-offline"
_PROVIDER = "ma_bench_gateway"
# codex-code-mode-host must sit next to codex: the shell tool runs through it
_TOOLS = ("codex", "codex-code-mode-host", "rg")


class CodexOfflineOptions(CodexOptions, UserMessageOptions):
    pass


class CodexOffline(Codex):
    options_model = CodexOfflineOptions
    options: CodexOfflineOptions

    @staticmethod
    def name() -> str:
        return "codex"

    def _cache_root(self) -> Path:
        return Path(os.environ.get("MA_BENCH_CODEX_CACHE", Path.home() / "codex-cache")).expanduser()

    async def install(self, environment) -> None:
        if await self._installed_codex_satisfies_version(environment):
            return
        if not self._version:
            self.logger.info("no Codex version pinned; using harbor's network install")
            return await super().install(environment)
        result = await environment.exec(command="uname -m")
        if (result.stdout or "").strip() not in ("x86_64", "amd64"):
            raise RuntimeError(f"codex offline cache only holds linux-x64, not {result.stdout!r}")
        cache = self._cache_root() / self._version / "linux-x64"
        if not all((cache / tool).is_file() for tool in _TOOLS):
            self.logger.warning(f"{cache} not cached; falling back to the network install")
            return await super().install(environment)
        await self.exec_as_root(environment, f"mkdir -p {_REMOTE_TMP}")
        for tool in _TOOLS:
            await environment.upload_file(cache / tool, f"{_REMOTE_TMP}/{tool}")
        await self.exec_as_root(
            environment,
            f"cd {_REMOTE_TMP} && install -m 755 {' '.join(_TOOLS)} /usr/local/bin/ && "
            f"rm -rf {_REMOTE_TMP} && codex --version",
        )

    def _build_effective_config(self, openai_base_url: str | None = None) -> dict[str, Any]:
        config = super()._build_effective_config(openai_base_url)
        if openai_base_url:
            config.setdefault("model_provider", _PROVIDER)
            config.setdefault("model_providers", {}).setdefault(_PROVIDER, {
                "name": "MA-Bench model gateway",
                "base_url": openai_base_url,
                "env_key": "OPENAI_API_KEY",
                "wire_api": "responses",
                "supports_websockets": False,
            })
        return config

    async def run(self, instruction: str, environment, context) -> None:
        instruction = compose(instruction, self.options, environment, self.logs_dir.parent)
        return await super().run(instruction, environment, context)
