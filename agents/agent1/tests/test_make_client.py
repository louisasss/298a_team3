import pytest
from agent import answer_schema, make_client
from anthropic_client import AnthropicClient
from config import load_config
from validate import load_schema

CONFIG = load_config()


# test: with the key set, the client is built from the config
def test_make_client_uses_config(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")
    client = make_client(CONFIG, "analysis")
    assert isinstance(client, AnthropicClient)
    assert client.model == CONFIG["model"]["name"]
    assert "if" not in client.output_schema


# test: a missing key fails fast with a clear message
def test_make_client_without_key(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(ValueError, match="API_KEY is not set"):
        make_client(CONFIG, "analysis")


# test: an unknown provider in the config fails loudly
def test_make_client_unknown_provider(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")
    config = {**CONFIG, "model": {**CONFIG["model"], "provider": "openai"}}
    with pytest.raises(ValueError, match="unsupported provider"):
        make_client(config, "analysis")


# The model can never send fallback_reason: only the fallback code sets it.
def test_answer_schema_drops_fallback_reason():
    for mode in ("analysis", "ci_pr", "ci_release"):
        assert "fallback_reason" not in answer_schema(mode)["properties"]


# A CI verdict must always say what to watch.
def test_answer_schema_requires_watch_in_ci_modes():
    assert "watch" in answer_schema("ci_pr")["required"]
    assert "watch" in answer_schema("ci_release")["required"]


# The full schema on disk is not changed, so parse_output still checks every rule.
def test_answer_schema_leaves_full_schema_unchanged():
    answer_schema("ci_pr")
    assert "fallback_reason" in load_schema("ci_output")["properties"]


# A release brief must say whether it is partial and which model wrote it.
def test_answer_schema_requires_release_fields():
    required = answer_schema("ci_release")["required"]
    assert "partial_brief" in required
    assert "llm_name" in required
