"""API dự phòng (chuẩn OpenAI) và chuỗi thử lần lượt khi Gemini hết lượt hoặc quá tải.

Thứ tự: Gemini (kèm các model Flash khác của Gemini) → các API dự phòng theo thứ tự trong PROVIDERS.
Chỉ API nào đã có key và đã chọn model mới được dùng.
"""
import json
import re
import urllib.error
import urllib.request

from .gemini_client import USER_AGENT, AIError, GeminiClient, load_key

# id → thông tin; thứ tự dict = thứ tự dự phòng
PROVIDERS = {
    "groq": {"label": "Groq", "base": "https://api.groq.com/openai/v1",
             "key_url": "https://console.groq.com/keys", "default_model": ""},
    "cerebras": {"label": "Cerebras", "base": "https://api.cerebras.ai/v1",
                 "key_url": "https://cloud.cerebras.ai", "default_model": ""},
    "openrouter": {"label": "OpenRouter (model :free)", "base": "https://openrouter.ai/api/v1",
                   "key_url": "https://openrouter.ai/keys", "default_model": "openrouter/free"},
    "mistral": {"label": "Mistral", "base": "https://api.mistral.ai/v1",
                "key_url": "https://console.mistral.ai/api-keys", "default_model": ""},
}
CAPACITY = (429, 500, 502, 503, 504)   # hết lượt / quá tải / hết giờ → thử API kế tiếp
_SKIP_MODEL = re.compile(r"whisper|tts|guard|embed|moderation|transcri|speech|audio|image|vision-only|ocr|rerank", re.I)


def _size(name):
    sizes = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)b\b", name.lower())]
    return max(sizes) if sizes else 0


def openai_model_rank(name):
    """Model lớn trước (đọc tiếng Việt tốt hơn); bỏ model nghe/nói/kiểm duyệt."""
    return (-_size(name), name)


class OpenAICompatClient:
    def __init__(self, provider, api_key, model="", timeout=90, opener=None):
        self.provider = provider
        self.base = PROVIDERS[provider]["base"]
        self.api_key = api_key
        self.model = model or PROVIDERS[provider]["default_model"]
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen
        self.last_model = self.model

    def _request(self, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": USER_AGENT, "Authorization": f"Bearer {self.api_key}"}
        req = urllib.request.Request(f"{self.base}/{path}", data=data, method="POST" if data else "GET",
                                     headers=headers)
        try:
            with self._open(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                err = json.loads(body).get("error") or {}
                message = err.get("message") if isinstance(err, dict) else str(err)
            except ValueError:
                message = None
            message = message or body[:300] or f"HTTP {e.code}"
            daily = e.code == 429 and bool(re.search(r"per day|daily|RPD|TPD|tokens per day|requests per day", message, re.I))
            raise AIError(f"{PROVIDERS[self.provider]['label']}: {message}", status=e.code, daily=daily) from None
        except (TimeoutError, OSError) as e:
            if isinstance(getattr(e, "reason", None), TimeoutError) or isinstance(e, TimeoutError):
                err = AIError(f"{PROVIDERS[self.provider]['label']} trả lời quá lâu", status=504)
                err.timeout = True
                raise err from None
            raise AIError(f"Không kết nối được {PROVIDERS[self.provider]['label']}: {getattr(e, 'reason', e)}") from None

    def list_models(self):
        r = self._request("models")
        names = [m.get("id", "") for m in r.get("data", []) if m.get("id") and m.get("active", True) is not False]
        names = [n for n in names if not _SKIP_MODEL.search(n)]
        if self.provider == "openrouter":   # chỉ model miễn phí
            names = [n for n in names if n.endswith(":free") or n == "openrouter/free"]
            names = ["openrouter/free"] + [n for n in names if n != "openrouter/free"]
            return names[:1] + sorted(names[1:], key=openai_model_rank)
        return sorted(names, key=openai_model_rank)

    def _chat(self, system, prompt, temperature, json_mode):
        if not self.model:
            raise AIError(f"{PROVIDERS[self.provider]['label']}: chưa chọn model")
        body = {"model": self.model, "temperature": temperature,
                "messages": ([{"role": "system", "content": system}] if system else [])
                + [{"role": "user", "content": prompt}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            r = self._request("chat/completions", body)
        except AIError as exc:
            # model không hỗ trợ chế độ JSON → hỏi lại không kèm, tự tách JSON trong câu trả lời
            if json_mode and exc.status == 400 and re.search(r"response_format|json", str(exc), re.I):
                body.pop("response_format")
                r = self._request("chat/completions", body)
            else:
                raise
        choices = r.get("choices") or []
        if not choices:
            raise AIError(f"{PROVIDERS[self.provider]['label']}: không có câu trả lời")
        self.last_model = r.get("model") or self.model
        content = (choices[0].get("message") or {}).get("content") or ""
        return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()

    def generate_text(self, system, prompt, temperature=0.2):
        return self._chat(system, prompt, temperature, json_mode=False)

    def generate_json(self, system, prompt, schema):
        guide = ("\n\nChỉ trả về MỘT đối tượng JSON, không kèm chữ nào khác, đúng cấu trúc (JSON schema):\n"
                 + json.dumps(schema, ensure_ascii=False))
        text = self._chat(system + guide, prompt, 0, json_mode=True)
        try:
            return json.loads(text)
        except ValueError:
            m = re.search(r"\{.*\}", text, re.S)
            if m:
                try:
                    return json.loads(m.group(0))
                except ValueError:
                    pass
            raise AIError(f"{PROVIDERS[self.provider]['label']}: JSON không hợp lệ", status=502) from None


class ChainClient:
    """Thử lần lượt từng API; API nào trả lời được thì dùng tiếp cho hết lượt (đỡ chờ API đang nghẽn)."""

    def __init__(self, clients):
        self.clients = list(clients)
        self.model = self.clients[0].model if self.clients else ""
        self.last_model = self.model
        self._start = 0

    def _label(self, c):
        return f"{getattr(c, 'provider', 'gemini')}:{c.last_model or c.model}"

    def _run(self, method, *args):
        if not self.clients:
            raise AIError("Chưa có API nào được cấu hình")
        errors = []
        order = self.clients[self._start:] + self.clients[:self._start]
        for c in order:
            try:
                out = getattr(c, method)(*args)
                self._start = self.clients.index(c)
                self.last_model = self._label(c)
                return out
            except AIError as exc:
                errors.append(exc)
                if exc.status in CAPACITY or exc.daily or exc.timeout or exc.status in (401, 403, 404, None):
                    continue
                raise
        last = errors[-1]
        err = AIError("Tất cả API đều lỗi — " + " | ".join(str(e)[:120] for e in errors), status=last.status,
                      daily=all(e.daily for e in errors))
        raise err

    def generate_json(self, system, prompt, schema):
        return self._run("generate_json", system, prompt, schema)

    def generate_text(self, system, prompt, temperature=0.2):
        return self._run("generate_text", system, prompt, temperature)


def build_chain(tracker, opener=None):
    """Gemini (model đã chọn) + các API dự phòng đã có key, đã chọn model và đang bật."""
    clients = []
    gem_key = load_key("gemini")
    gem_model = tracker.get_setting("ai_model") or ""
    if gem_key and gem_model:
        clients.append(GeminiClient(gem_key, gem_model, **({"opener": opener} if opener else {})))
    backups = tracker.get_setting("ai_backups") or {}
    for pid in PROVIDERS:
        cfg = backups.get(pid) or {}
        key = load_key(pid)
        model = cfg.get("model") or PROVIDERS[pid]["default_model"]
        if cfg.get("enabled") and key and model:
            clients.append(OpenAICompatClient(pid, key, model, **({"opener": opener} if opener else {})))
    return ChainClient(clients)
