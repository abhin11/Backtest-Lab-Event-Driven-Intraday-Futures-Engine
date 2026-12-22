from pathlib import Path
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import httpx
import pytest

from backtester.ai_studio import (
    build_starter_template,
    delete_saved_custom_strategy,
    generate_strategy_draft,
    list_saved_custom_strategies,
    save_custom_strategy,
    verify_strategy_draft,
)
from backtester.api import create_app
from backtester.custom_strategies import validate_strategy_ast
from backtester.llm import generate_text, get_public_ai_settings, list_ollama_models, save_ai_settings


def test_ai_settings_persistence_and_key_masking(tmp_path: Path):
    saved = save_ai_settings(
        tmp_path,
        provider="openai",
        model="gpt-4.1",
        api_key="sk-test-secret-12345678",
    )
    assert saved["provider"] == "openai"
    openai_meta = next(item for item in saved["providers"] if item["key"] == "openai")
    assert openai_meta["has_saved_key"] is True
    assert openai_meta["masked_key"] == "sk-t...5678"
    assert "sk-test-secret-12345678" not in json.dumps(saved)

    cleared = save_ai_settings(tmp_path, provider="openai", clear_api_key=True)
    openai_meta_after = next(item for item in cleared["providers"] if item["key"] == "openai")
    assert openai_meta_after["has_saved_key"] is False


def test_llm_adapters_ollama_apis_and_cli(tmp_path: Path, monkeypatch):
    # Ollama models + chat
    ollama_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"models": [{"name": "qwen2.5-coder:14b"}]})
            if req.url.path.endswith("/api/tags")
            else httpx.Response(200, json={"message": {"content": "OK"}})
        )
    )
    assert list_ollama_models("http://localhost:11434", client=ollama_client) == ["qwen2.5-coder:14b"]
    save_ai_settings(tmp_path, provider="ollama", model="qwen2.5-coder:14b", base_url="http://localhost:11434")
    res = generate_text(tmp_path, system_prompt="sys", user_prompt="usr", client=ollama_client)
    assert res["text"] == "OK"

    # Gemini
    gemini_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "GEMINI_OK"}]}}]})
        )
    )
    save_ai_settings(tmp_path, provider="gemini", model="gemini-2.5-flash", api_key="gem-key-123456")
    assert generate_text(tmp_path, system_prompt="s", user_prompt="u", client=gemini_client)["text"] == "GEMINI_OK"

    # Anthropic
    claude_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"content": [{"type": "text", "text": "CLAUDE_OK"}]})
        )
    )
    save_ai_settings(tmp_path, provider="anthropic", model="claude-sonnet-4-20250514", api_key="ant-key-123456")
    assert generate_text(tmp_path, system_prompt="s", user_prompt="u", client=claude_client)["text"] == "CLAUDE_OK"

    # Subscription CLI
    monkeypatch.setattr("backtester.llm.shutil.which", lambda name: f"/usr/bin/{name}")
    save_ai_settings(tmp_path, provider="cli_codex", model="")
    cli_res = generate_text(
        tmp_path,
        system_prompt="sys",
        user_prompt="usr",
        cli_runner=lambda cmd, **kwargs: SimpleNamespace(returncode=0, stdout="CLI_OK", stderr=""),
    )
    assert cli_res["text"] == "CLI_OK"


def test_ast_security_blocks_unsafe_code():
    bad_import = "import os\nfrom backtester.strategy import Strategy\nclass X(Strategy):\n    def on_bar(self, d, i): pass\n"
    with pytest.raises(ValueError, match="Disallowed import"):
        validate_strategy_ast(bad_import)

    bad_call = "from backtester.strategy import Strategy\nclass X(Strategy):\n    def on_bar(self, d, i):\n        eval('1+1')\n"
    with pytest.raises(ValueError, match="Disallowed builtin"):
        validate_strategy_ast(bad_call)

    bad_dunder = "from backtester.strategy import Strategy\nclass X(Strategy):\n    def on_bar(self, d, i):\n        return Strategy.__subclasses__()\n"
    with pytest.raises(ValueError, match="Disallowed attribute"):
        validate_strategy_ast(bad_dunder)


def test_ai_studio_template_verify_save_run_and_delete(tmp_path: Path):
    draft = build_starter_template(market="mes", strategy_key="custom_test_ai_orb")
    verified = verify_strategy_draft(draft["python_code"], draft["yaml_config"], root=tmp_path)
    assert verified["valid"] is True
    assert verified["strategy_key"] == "custom_test_ai_orb"

    saved = save_custom_strategy(tmp_path, python_code=draft["python_code"], yaml_config=draft["yaml_config"])
    assert saved["saved"] is True
    assert (tmp_path / "custom_strategies" / "custom_test_ai_orb.py").is_file()
    assert (tmp_path / "configs" / "custom_test_ai_orb.yaml").is_file()

    listed = list_saved_custom_strategies(tmp_path)
    assert len(listed) == 1 and listed[0]["strategy_key"] == "custom_test_ai_orb"

    # Mock LLM generation round-trip
    mock_json = json.dumps({
        "strategy_key": "custom_mock_generated",
        "label": "Mock Generated",
        "description": "Test strategy generated by mock LLM.",
        "summary": "Buys breakout on sample bars.",
        "python_code": draft["python_code"].replace("custom_test_ai_orb", "custom_mock_generated"),
        "yaml_config": draft["yaml_config"].replace("custom_test_ai_orb", "custom_mock_generated"),
    })
    generated = generate_strategy_draft(
        tmp_path,
        prompt="Buy 15m breakout",
        llm_caller=lambda *args, **kwargs: {"text": f"```json\n{mock_json}\n```", "provider": "mock", "model": "mock-1"},
    )
    assert generated["verification"]["valid"] is True
    assert generated["strategy_key"] == "custom_mock_generated"

    # End-to-end API routes + run saved custom strategy on tiny CSV
    sample_csv = tmp_path / "input" / "tiny.csv"
    sample_csv.parent.mkdir(parents=True)
    lines = ["timestamp,open,high,low,close,volume"]
    for m in range(45):
        ts = f"2026-01-02 09:{15 + m:02d}:00" if m < 45 else "2026-01-02 10:00:00"
        base = 5000 + m * 0.5
        lines.append(f"{ts},{base},{base+1.5},{base-1.0},{base+0.4},100")
    sample_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")

    client = TestClient(create_app(tmp_path))
    strat_list = client.get("/api/v1/strategies").json()["strategies"]
    assert any(s["key"] == "custom_test_ai_orb" and s["is_custom"] is True for s in strat_list)

    cfg = verified["normalized_config"]
    cfg["data"]["source"] = "file"
    cfg["data"]["path"] = "input/tiny.csv"
    cfg["data"]["source_timezone"] = "America/New_York"
    cfg["data"]["target_timezone"] = "America/New_York"
    cfg["data"]["timestamps_are_bar_end"] = False
    run_res = client.post("/api/v1/runs", json={"config": cfg})
    assert run_res.status_code == 201, run_res.text

    del_res = client.delete("/api/v1/ai/strategies/custom_test_ai_orb")
    assert del_res.status_code == 200
    assert list_saved_custom_strategies(tmp_path) == []
