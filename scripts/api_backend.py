from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"


class ApiBackendError(RuntimeError):
    pass


def _extract_output_text(data: dict[str, Any]) -> str:
    direct_text = data.get("output_text")
    if isinstance(direct_text, str) and direct_text.strip():
        return direct_text

    parts: list[str] = []
    for item in data.get("output", []) or []:
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []) or []:
            if not isinstance(content, dict):
                continue
            text = content.get("text")
            if isinstance(text, str):
                parts.append(text)

    text = "\n".join(part for part in parts if part).strip()
    if not text:
        raise ApiBackendError("OpenAI API response did not contain output text.")
    return text


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def create_openai_markdown(
    *,
    prompt: str,
    task_dir: Path,
    prefix: str,
    model: str,
    reasoning_effort: str,
    timeout_seconds: int,
    max_output_tokens: int,
    dry_run: bool,
) -> str:
    artifact_dir = task_dir / "artifacts"
    request_summary_path = artifact_dir / f"{prefix}_api_request.json"
    response_path = artifact_dir / f"{prefix}_api_response.json"
    error_path = artifact_dir / f"{prefix}_api_error.txt"

    summary = {
        "provider": "openai",
        "endpoint": OPENAI_RESPONSES_URL,
        "model": model,
        "reasoning_effort": reasoning_effort,
        "timeout_seconds": timeout_seconds,
        "max_output_tokens": max_output_tokens,
        "prompt_chars": len(prompt),
        "dry_run": dry_run,
    }
    _write_json(request_summary_path, summary)
    error_path.write_text("", encoding="utf-8")

    if dry_run:
        return (
            "[DRY RUN]\n"
            f"OpenAI Responses API model={model} reasoning_effort={reasoning_effort} "
            f"max_output_tokens={max_output_tokens}"
        )

    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        message = "OPENAI_API_KEY is not set; cannot use OpenAI API fallback."
        error_path.write_text(message, encoding="utf-8")
        raise ApiBackendError(message)

    body: dict[str, Any] = {
        "model": model,
        "input": prompt,
        "max_output_tokens": max_output_tokens,
        "store": False,
    }
    if reasoning_effort:
        body["reasoning"] = {"effort": reasoning_effort}

    request = urllib.request.Request(
        OPENAI_RESPONSES_URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            response_body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        response_body = exc.read().decode("utf-8", errors="replace")
        message = f"OpenAI API HTTP {exc.code}: {response_body}"
        error_path.write_text(message, encoding="utf-8")
        raise ApiBackendError(message) from exc
    except urllib.error.URLError as exc:
        message = f"OpenAI API request failed: {exc}"
        error_path.write_text(message, encoding="utf-8")
        raise ApiBackendError(message) from exc

    elapsed = time.time() - started
    try:
        data = json.loads(response_body)
    except json.JSONDecodeError as exc:
        message = "OpenAI API returned invalid JSON."
        error_path.write_text(message + "\n" + response_body, encoding="utf-8")
        raise ApiBackendError(message) from exc

    data["_workflow_api_summary"] = {
        "elapsed_seconds": round(elapsed, 3),
        "model": model,
    }
    _write_json(response_path, data)
    return _extract_output_text(data)
