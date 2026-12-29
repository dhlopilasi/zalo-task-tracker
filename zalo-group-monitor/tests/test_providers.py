import io
import json
import urllib.error

import pytest

from src.ai import gemini_client
from src.ai.gemini_client import AIError
from src.ai.providers import ChainClient, OpenAICompatClient, build_chain
from src.database.repository import Repository
from src.database.tracker import Tracker


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ok_chat(content, model="m"):
    return Resp(json.dumps({"model": model, "choices": [{"message": {"content": content}}]}).encode())


def http_error(url, code, message):
    return urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(json.dumps({"error": {"message": message}}).encode()))


def test_openai_client_json_and_auth_header():
    seen = []

    def opener(req, timeout):
        seen.append((req.full_url, req.get_header("Authorization"), json.loads(req.data)))
        return ok_chat('<think>suy nghĩ</think>{"items": [{"id": 1}]}', model="llama-x")

    c = OpenAICompatClient("groq", "k1", "llama-x", opener=opener)
    assert c.generate_json("sys", "p", {"type": "OBJECT"}) == {"items": [{"id": 1}]}
    url, auth, body = seen[0]
    assert url == "https://api.groq.com/openai/v1/chat/completions" and auth == "Bearer k1"
    assert body["response_format"] == {"type": "json_object"} and "JSON" in body["messages"][0]["content"]


def test_requests_send_own_user_agent():
    """Cloudflare (Groq) answers error 1010 to the default Python-urllib agent."""
    agents = []

    def opener(req, timeout):
        agents.append(req.get_header("User-agent"))
        if "generativelanguage" in req.full_url:
            return Resp(json.dumps({"models": []}).encode())
        return Resp(json.dumps({"data": []}).encode())

    OpenAICompatClient("groq", "k", "m", opener=opener).list_models()
    gemini_client.GeminiClient("k", "m", opener=opener).list_models()
    assert len(agents) == 2 and all(a and "urllib" not in a.lower() for a in agents)


def test_openai_client_retries_without_json_mode():
    bodies = []

    def opener(req, timeout):
        body = json.loads(req.data)
        bodies.append(body)
        if "response_format" in body:
            raise http_error(req.full_url, 400, "response_format is not supported by this model")
        return ok_chat('Đây: {"items": []} xong')

    assert OpenAICompatClient("openrouter", "k", opener=opener).generate_json("s", "p", {}) == {"items": []}
    assert bodies[0]["model"] == "openrouter/free" and "response_format" not in bodies[1]


def test_openai_client_marks_daily_quota():
    def opener(req, timeout):
        raise http_error(req.full_url, 429, "Rate limit reached: tokens per day (TPD)")

    with pytest.raises(AIError) as e:
        OpenAICompatClient("groq", "k", "m", opener=opener).generate_text("s", "p")
    assert e.value.status == 429 and e.value.daily


def test_openrouter_lists_only_free_models():
    def opener(req, timeout):
        return Resp(json.dumps({"data": [{"id": "a/paid-70b"}, {"id": "b/small-8b:free"}, {"id": "c/big-70b:free"},
                                         {"id": "openai/whisper:free"}]}).encode())

    assert OpenAICompatClient("openrouter", "k", opener=opener).list_models() == [
        "openrouter/free", "c/big-70b:free", "b/small-8b:free"]


class Fake:
    def __init__(self, name, error=None):
        self.provider, self.model, self.last_model, self.error, self.calls = name, name + "-m", name + "-m", error, 0

    def generate_json(self, system, prompt, schema):
        self.calls += 1
        if self.error:
            raise self.error
        return {"items": [], "by": self.provider}


def test_chain_falls_through_and_sticks():
    a = Fake("gemini", AIError("quota", status=429, daily=True))
    b = Fake("groq", AIError("busy", status=503))
    c = Fake("cerebras")
    chain = ChainClient([a, b, c])
    assert chain.generate_json("s", "p", {})["by"] == "cerebras" and chain.last_model == "cerebras:cerebras-m"
    chain.generate_json("s", "p", {})
    assert (a.calls, b.calls, c.calls) == (1, 1, 2)   # lần sau đi thẳng tới API đã chạy được


def test_chain_reports_all_errors():
    chain = ChainClient([Fake("gemini", AIError("hết lượt", status=429, daily=True)),
                         Fake("groq", AIError("hết lượt ngày", status=429, daily=True))])
    with pytest.raises(AIError) as e:
        chain.generate_json("s", "p", {})
    assert e.value.daily and "Tất cả API" in str(e.value)


def test_chain_stops_on_real_request_error():
    chain = ChainClient([Fake("gemini", AIError("bad request", status=400)), Fake("groq")])
    with pytest.raises(AIError):
        chain.generate_json("s", "p", {})


def test_build_chain_uses_only_configured_providers(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini_client, "KEY_FILE", tmp_path / "secrets.json")
    for v in ("GEMINI_API_KEY", "GROQ_API_KEY", "CEREBRAS_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    tracker = Tracker(Repository(tmp_path / "t.db").conn)
    assert build_chain(tracker).clients == []
    gemini_client.save_key("g", "gemini")
    gemini_client.save_key("q", "groq")
    gemini_client.save_key("o", "openrouter")
    tracker.set_setting("ai_model", "gemini-x-flash")
    tracker.set_setting("ai_backups", {"groq": {"model": "llama-70b", "enabled": True},
                                       "openrouter": {"model": "", "enabled": True},
                                       "mistral": {"model": "m", "enabled": True}})   # mistral chưa có key
    chain = build_chain(tracker)
    assert [(getattr(c, "provider", "gemini"), c.model) for c in chain.clients] == [
        ("gemini", "gemini-x-flash"), ("groq", "llama-70b"), ("openrouter", "openrouter/free")]
    assert oct((tmp_path / "secrets.json").stat().st_mode)[-3:] == "600"
