import pytest
from agent import make_client
from anthropic_client import AnthropicClient
from config import load_config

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