from __future__ import annotations

import json
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"
DEFAULT_MAX_ROUNDS = 3
DEFAULTS: dict[str, Any] = {
    "max_rounds": DEFAULT_MAX_ROUNDS,
    "codex_model": "gpt-5.4",
    "codex_reasoning_effort": "high",
    "claude_model": "",
    "claude_effort": "max",
    "codex_bin": "codex",
    "claude_bin": "claude",
    "agent_backend": "cli",
    "api_fallback_enabled": True,
    "openai_api_model": "gpt-5.4",
    "openai_api_reasoning_effort": "high",
    "openai_api_timeout_seconds": 600,
    "openai_api_max_output_tokens": 12000,
    "agent_cli_timeout_seconds": 1800,
    "matlab_timeout_seconds": 300,
    "matlab_max_files": 20,
    "allow_large_matlab_scan": False,
    "code_snapshot_max_depth": 4,
    "code_snapshot_max_entries": 200,
    "key_files_max_count": 50,
}


def load_config(path: Path | None = None) -> dict[str, Any]:
    config_path = (path or DEFAULT_CONFIG_PATH).resolve()
    if not config_path.exists():
        data = dict(DEFAULTS)
        data["_config_path"] = str(config_path)
        return data

    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Workflow config must be a JSON object: {config_path}")

    merged = dict(DEFAULTS)
    merged.update(data)
    data = merged
    data["_config_path"] = str(config_path)
    return data


def get_string(config: dict[str, Any], key: str, cli_value: str | None = None) -> str:
    raw_value = cli_value if cli_value is not None else config.get(key, DEFAULTS.get(key, ""))
    value = str(raw_value).strip()
    if not value:
        raise ValueError(f"{key} must not be empty.")
    return value


def get_optional_string(
    config: dict[str, Any], key: str, cli_value: str | None = None
) -> str | None:
    raw_value = cli_value if cli_value is not None else config.get(key, DEFAULTS.get(key, ""))
    value = str(raw_value).strip()
    return value or None


def get_int(
    config: dict[str, Any],
    key: str,
    cli_value: int | None = None,
    *,
    minimum: int = 1,
) -> int:
    raw_value = cli_value if cli_value is not None else config.get(key, DEFAULTS.get(key))
    try:
        value = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be an integer >= {minimum}.") from exc

    if value < minimum:
        raise ValueError(f"{key} must be >= {minimum}.")
    return value


def get_bool(config: dict[str, Any], key: str, cli_value: bool | None = None) -> bool:
    if cli_value is not None:
        return bool(cli_value)

    raw_value = config.get(key, DEFAULTS.get(key, False))
    if isinstance(raw_value, bool):
        return raw_value
    if isinstance(raw_value, str):
        normalized = raw_value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    raise ValueError(f"{key} must be a boolean.")


def get_agent_backend(config: dict[str, Any], cli_value: str | None = None) -> str:
    value = get_string(config, "agent_backend", cli_value).lower()
    if value not in {"cli", "api", "auto"}:
        raise ValueError("agent_backend must be one of: cli, api, auto.")
    return value


def resolve_max_rounds(cli_value: int | None, config: dict[str, Any]) -> int:
    return get_int(config, "max_rounds", cli_value, minimum=1)
