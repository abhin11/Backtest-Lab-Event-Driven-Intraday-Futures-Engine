"""Unified multi-provider LLM client supporting APIs, local Ollama, and subscription CLIs."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

import httpx


DEFAULT_TIMEOUT_SECONDS = 90.0

PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "ollama": {
        "label": "Ollama (Local)",
        "kind": "local",
        "base_url": "http://localhost:11434",
        "default_model": "qwen2.5-coder:14b",
        "requires_key": False,
        "env_var": None,
    },
    "openai": {
        "label": "OpenAI API",
        "kind": "api",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4.1",
        "requires_key": True,
        "env_var": "OPENAI_API_KEY",
    },
    "gemini": {
        "label": "Google Gemini API",
        "kind": "api",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-flash",
        "requires_key": True,
        "env_var": "GEMINI_API_KEY",
    },
    "anthropic": {
        "label": "Anthropic Claude API",
        "kind": "api",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-20250514",
        "requires_key": True,
        "env_var": "ANTHROPIC_API_KEY",
    },
    "openai_compatible": {
        "label": "OpenAI-Compatible (Groq / DeepSeek / OpenRouter / LM Studio)",
        "kind": "api",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "requires_key": False,
        "env_var": "OPENAI_COMPAT_API_KEY",
    },
    "cli_codex": {
        "label": "ChatGPT Subscription (Codex CLI)",
        "kind": "subscription_cli",
        "base_url": "",
        "default_model": "",
        "requires_key": False,
        "env_var": None,
        "binary": "codex",
    },
    "cli_claude": {
        "label": "Claude Subscription (Claude CLI)",
        "kind": "subscription_cli",
        "base_url": "",
        "default_model": "",
        "requires_key": False,
        "env_var": None,
        "binary": "claude",
    },
    "cli_gemini": {
        "label": "Gemini CLI (Google Account)",
        "kind": "subscription_cli",
        "base_url": "",
        "default_model": "",
        "requires_key": False,
        "env_var": None,
        "binary": "gemini",
    },
}


def _settings_path(root: Path) -> Path:
    path = root / "output" / "ai" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _mask_key(secret: str | None) -> str:
    if not secret:
        return ""
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}...{secret[-4:]}"


def _read_raw_settings(root: Path) -> dict[str, Any]:
    path = _settings_path(root)
    if not path.is_file():
        return {"provider": "ollama", "model": PROVIDER_DEFAULTS["ollama"]["default_model"], "base_url": PROVIDER_DEFAULTS["ollama"]["base_url"], "api_keys": {}}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            loaded.setdefault("api_keys", {})
            return loaded
    except (OSError, ValueError):
        pass
    return {"provider": "ollama", "model": PROVIDER_DEFAULTS["ollama"]["default_model"], "base_url": PROVIDER_DEFAULTS["ollama"]["base_url"], "api_keys": {}}


def get_public_ai_settings(root: Path) -> dict[str, Any]:
    raw = _read_raw_settings(root)
    provider = str(raw.get("provider") or "ollama")
    if provider not in PROVIDER_DEFAULTS:
        provider = "ollama"
    saved_keys = raw.get("api_keys") if isinstance(raw.get("api_keys"), dict) else {}

    providers_meta = []
    for key, meta in PROVIDER_DEFAULTS.items():
        env_name = meta.get("env_var")
        env_set = bool(env_name and os.environ.get(env_name))
        stored = saved_keys.get(key) or ""
        cli_available = bool(meta.get("binary") and shutil.which(meta["binary"]))
        providers_meta.append({
            "key": key,
            "label": meta["label"],
            "kind": meta["kind"],
            "default_base_url": meta["base_url"],
            "default_model": meta["default_model"],
            "requires_key": meta["requires_key"],
            "has_saved_key": bool(stored),
            "masked_key": _mask_key(stored),
            "env_var": env_name,
            "has_env_key": env_set,
            "cli_available": cli_available,
        })

    return {
        "provider": provider,
        "model": raw.get("model") or PROVIDER_DEFAULTS[provider]["default_model"],
        "base_url": raw.get("base_url") if raw.get("base_url") is not None else PROVIDER_DEFAULTS[provider]["base_url"],
        "temperature": float(raw.get("temperature") if raw.get("temperature") is not None else 0.2),
        "providers": providers_meta,
    }


def save_ai_settings(
    root: Path,
    *,
    provider: str,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    temperature: float | None = None,
) -> dict[str, Any]:
    if provider not in PROVIDER_DEFAULTS:
        raise ValueError(f"Unsupported AI provider: {provider}")
    raw = _read_raw_settings(root)
    saved_keys = raw.get("api_keys") if isinstance(raw.get("api_keys"), dict) else {}

    if clear_api_key:
        saved_keys.pop(provider, None)
    elif api_key is not None and api_key.strip():
        saved_keys[provider] = api_key.strip()

    raw["provider"] = provider
    raw["model"] = (model if model is not None else raw.get("model") or PROVIDER_DEFAULTS[provider]["default_model"]).strip()
    raw["base_url"] = (base_url if base_url is not None else PROVIDER_DEFAULTS[provider]["base_url"]).strip()
    if temperature is not None:
        raw["temperature"] = max(0.0, min(1.0, float(temperature)))
    raw["api_keys"] = saved_keys

    _settings_path(root).write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return get_public_ai_settings(root)


def _resolve_runtime_config(root: Path, override: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = _read_raw_settings(root)
    cfg = dict(override or {})
    provider = str(cfg.get("provider") or raw.get("provider") or "ollama")
    if provider not in PROVIDER_DEFAULTS:
        raise ValueError(f"Unsupported AI provider: {provider}")
    meta = PROVIDER_DEFAULTS[provider]
    saved_keys = raw.get("api_keys") if isinstance(raw.get("api_keys"), dict) else {}
    env_var = meta.get("env_var")
    api_key = (
        str(cfg["api_key"]).strip()
        if cfg.get("api_key")
        else str(saved_keys.get(provider) or (os.environ.get(env_var) if env_var else "") or "").strip()
    )
    model = str(cfg.get("model") or raw.get("model") or meta["default_model"]).strip()
    base_url = str(cfg.get("base_url") if cfg.get("base_url") is not None else (raw.get("base_url") or meta["base_url"])).strip().rstrip("/")
    temperature = float(cfg.get("temperature") if cfg.get("temperature") is not None else (raw.get("temperature") if raw.get("temperature") is not None else 0.2))
    return {
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
        "temperature": temperature,
    }


def list_ollama_models(base_url: str = "http://localhost:11434", client: httpx.Client | None = None) -> list[str]:
    url = f"{base_url.rstrip('/')}/api/tags"
    own = client is None
    http = client or httpx.Client(timeout=8.0)
    try:
        resp = http.get(url)
        resp.raise_for_status()
        data = resp.json()
    finally:
        if own:
            http.close()
    models = []
    for item in data.get("models") or []:
        name = item.get("name") or item.get("model")
        if name:
            models.append(str(name))
    return models


def _call_cli(binary: str, prompt: str, model: str, runner=subprocess.run) -> str:
    exe = shutil.which(binary)
    if not exe:
        raise RuntimeError(f"CLI '{binary}' was not found on PATH. Install and sign in to {binary} CLI first.")
    if binary == "codex":
        cmd = [exe, "exec"]
        if model:
            cmd.extend(["-m", model])
        cmd.append(prompt)
    elif binary == "claude":
        cmd = [exe, "-p", prompt]
        if model:
            cmd.extend(["--model", model])
    else:  # gemini
        cmd = [exe, "-p", prompt]
        if model:
            cmd.extend(["-m", model])

    proc = runner(cmd, capture_output=True, text=True, timeout=120, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"{binary} CLI failed (exit {proc.returncode}): {detail[:400]}")
    out = (proc.stdout or "").strip()
    if not out:
        raise RuntimeError(f"{binary} CLI returned empty output")
    return out


def generate_text(
    root: Path,
    *,
    system_prompt: str,
    user_prompt: str,
    override: dict[str, Any] | None = None,
    client: httpx.Client | None = None,
    cli_runner=subprocess.run,
) -> dict[str, Any]:
    """Send a completion request to the configured API provider, local Ollama, or subscription CLI."""
    cfg = _resolve_runtime_config(root, override)
    provider = cfg["provider"]
    model = cfg["model"]
    base_url = cfg["base_url"]
    api_key = cfg["api_key"]
    temperature = cfg["temperature"]
    meta = PROVIDER_DEFAULTS[provider]

    if meta["requires_key"] and not api_key:
        env_hint = meta.get("env_var") or "API key"
        raise ValueError(f"{meta['label']} requires an API key (enter it in AI Studio settings or set {env_hint}).")

    if meta["kind"] == "subscription_cli":
        combined = f"{system_prompt}\n\nUSER REQUEST:\n{user_prompt}"
        text = _call_cli(meta["binary"], combined, model, runner=cli_runner)
        return {"text": text, "provider": provider, "model": model or meta["binary"]}

    own = client is None
    http = client or httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS)
    try:
        if provider == "ollama":
            resp = http.post(
                f"{base_url}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "options": {"temperature": temperature},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = str(((data.get("message") or {}).get("content")) or "").strip()
            return {"text": text, "provider": provider, "model": model}

        if provider == "gemini":
            resp = http.post(
                f"{base_url}/models/{model}:generateContent",
                params={"key": api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": temperature},
                },
            )
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
            text = "".join(str(part.get("text") or "") for part in parts).strip()
            return {"text": text, "provider": provider, "model": model}

        if provider == "anthropic":
            resp = http.post(
                f"{base_url}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 4096,
                    "temperature": temperature,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            blocks = data.get("content") or []
            text = "".join(str(block.get("text") or "") for block in blocks if block.get("type") == "text").strip()
            return {"text": text, "provider": provider, "model": model}

        # OpenAI or OpenAI-compatible chat completions
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        resp = http.post(
            f"{base_url}/chat/completions",
            headers=headers,
            json={
                "model": model,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        text = str(((choices[0].get("message") or {}).get("content")) or "").strip() if choices else ""
        return {"text": text, "provider": provider, "model": model}
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:300]
        raise RuntimeError(f"{meta['label']} returned HTTP {exc.response.status_code}: {detail}") from exc
    except httpx.RequestError as exc:
        raise RuntimeError(f"Could not reach {meta['label']} at {base_url}: {exc}") from exc
    finally:
        if own:
            http.close()


def test_connection(
    root: Path,
    *,
    override: dict[str, Any] | None = None,
    client: httpx.Client | None = None,
    cli_runner=subprocess.run,
) -> dict[str, Any]:
    """Quick connectivity test returning provider status and sample reply."""
    cfg = _resolve_runtime_config(root, override)
    if cfg["provider"] == "ollama":
        models = list_ollama_models(cfg["base_url"], client=client)
        res = generate_text(
            root,
            system_prompt="Reply with the single word OK.",
            user_prompt="Ping",
            override=override,
            client=client,
            cli_runner=cli_runner,
        )
        return {"ok": True, "provider": cfg["provider"], "model": res["model"], "reply": res["text"][:80], "available_models": models}

    res = generate_text(
        root,
        system_prompt="Reply with the single word OK.",
        user_prompt="Ping",
        override=override,
        client=client,
        cli_runner=cli_runner,
    )
    return {"ok": True, "provider": res["provider"], "model": res["model"], "reply": res["text"][:80]}
