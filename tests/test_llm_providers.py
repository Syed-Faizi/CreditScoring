import json

import httpx
import pytest

from app.config import load_config
from app.services.llm_client import LLMClient, LLMUnavailable

ASK = [{"role": "user", "content": "hi"}]


@pytest.fixture
def cloudflare(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "cloudflare")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc123")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "secret-token")
    return load_config


def client(cfg, content="ok", status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})
    return LLMClient(cfg.settings["llm"], transport=httpx.MockTransport(handler))


def test_cloudflare_request(cloudflare):
    seen = []
    assert client(cloudflare(), seen=seen).chat(ASK) == "ok"
    assert str(seen[0].url) == "https://api.cloudflare.com/client/v4/accounts/acc123/ai/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer secret-token"
    assert json.loads(seen[0].content)["model"].startswith("@cf/")


def test_secrets_stay_out_of_config_and_health(cloudflare):
    cfg = cloudflare()
    shown = json.dumps(cfg.as_dict(), default=str) + json.dumps(client(cfg).health())
    assert "secret-token" not in shown and "acc123" not in shown


def test_switching_provider_needs_only_its_name(monkeypatch):
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "lmstudio")
    llm = load_config().settings["llm"]
    assert ":1234/v1" in llm["base_url"] and llm["api_key_env"] is None
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    with pytest.raises(ValueError, match="unknown LLM provider"):
        load_config()


def test_missing_key_is_explained(cloudflare, monkeypatch):
    cfg = cloudflare()
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "")
    c = client(cfg)
    with pytest.raises(LLMUnavailable, match="CLOUDFLARE_API_TOKEN"):
        c.chat(ASK)
    assert c.health()["reachable"] is False


def test_rejected_key_is_explained_without_the_url(cloudflare):
    with pytest.raises(LLMUnavailable, match="check the API key") as err:
        client(cloudflare(), status=401).chat(ASK)
    assert "acc123" not in str(err.value)


def test_parsed_json_content_is_accepted(cloudflare):
    assert json.loads(client(cloudflare(), content={"a": 1}).chat(ASK)) == {"a": 1}


@pytest.mark.parametrize("enabled", [True, False])
def test_schema_mode_is_per_provider(cloudflare, enabled):
    cfg, seen = cloudflare(), []
    cfg.settings["llm"]["json_schema"] = enabled
    client(cfg, content="{}", seen=seen).chat(ASK, json_schema={"type": "object"})
    assert ("response_format" in json.loads(seen[0].content)) is enabled
