"""Gọi Gemini API (Google AI Studio) qua REST — chỉ dùng thư viện chuẩn, model chạy trên máy chủ của Google."""
import json
import os
import re
import time
import urllib.error
import urllib.request

from config import DATA_DIR

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
KEY_FILE = DATA_DIR / "secrets.json"
# Generic client name; Cloudflare in front of some providers (Groq) blocks "Python-urllib/x.y" with error 1010.
USER_AGENT = "zalo-task-tracker/0.3 (+local)"


class AIError(Exception):
    def __init__(self, message, status=None, retry_after=None, daily=False):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after   # giây, nếu API báo
        self.daily = daily               # hết hạn mức trong ngày → chờ sang ngày
        self.timeout = False


def load_key(provider="gemini"):
    """Biến môi trường <PROVIDER>_API_KEY (vd GEMINI_API_KEY, GROQ_API_KEY) thắng file data/secrets.json."""
    key = os.getenv(f"{provider.upper()}_API_KEY", "").strip()
    if key:
        return key
    try:
        return json.loads(KEY_FILE.read_text()).get(f"{provider}_api_key", "").strip()
    except (OSError, ValueError):
        return ""


def save_key(key, provider="gemini"):
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(KEY_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    data[f"{provider}_api_key"] = key.strip()
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.chmod(KEY_FILE, 0o600)


def _parse_error(status, body):
    try:
        err = json.loads(body).get("error", {})
    except ValueError:
        err = {}
    message = err.get("message") or body[:300] or f"HTTP {status}"
    retry_after = None
    daily = False
    for d in err.get("details", []) or []:
        delay = d.get("retryDelay")
        if delay:
            m = re.match(r"([\d.]+)s", delay)
            retry_after = float(m.group(1)) if m else None
        for v in d.get("violations", []) or []:
            if "PerDay" in (v.get("quotaId") or ""):
                daily = True
    if status == 429 and re.search(r"per day|PerDay|daily", message, re.I):
        daily = True
    if status == 429 and re.search(r"limit:\s*0\b", message):
        # model không có trong gói miễn phí (hạn mức = 0) → không phải hết lượt
        daily = True
        message = "Model này không có trong gói miễn phí, hãy chọn model Flash hoặc Flash-Lite khác. " + message
    return AIError(message, status=status, retry_after=retry_after, daily=daily)


class GeminiClient:
    RETRY_DELAYS = (5, 20)   # model quá tải (503/500) thường hết sau vài giây

    def __init__(self, api_key, model="", timeout=90, opener=None, sleep=time.sleep):
        self.api_key = api_key
        self.model = model.removeprefix("models/")
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep
        self.last_model = self.model   # model đã thực sự trả lời lần gọi gần nhất
        self._sticky = None            # model dự phòng đã chạy được → dùng tiếp trong cùng lượt

    def _request(self, path, payload=None):
        for delay in (*self.RETRY_DELAYS, None):
            try:
                return self._request_once(path, payload)
            except AIError as exc:
                # hết giờ chờ (504 do mình đặt) → đổi model luôn, thử lại cùng model chỉ tốn thêm thời gian
                if delay is None or exc.status not in (500, 502, 503) or exc.timeout:
                    raise
                self._sleep(delay)

    def _request_once(self, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(f"{API_BASE}/{path}", data=data, method="POST" if data else "GET",
                                     headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                                              "x-goog-api-key": self.api_key})
        try:
            with self._open(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise _parse_error(e.code, e.read().decode("utf-8", "replace")) from None
        except (TimeoutError, OSError) as e:   # gồm cả socket timeout và URLError
            if isinstance(getattr(e, "reason", None), TimeoutError) or isinstance(e, TimeoutError):
                err = AIError("Gemini trả lời quá lâu (hết giờ chờ)", status=504)
                err.timeout = True
                raise err from None
            raise AIError(f"Không kết nối được Gemini API: {getattr(e, 'reason', e)}") from None

    def list_models(self):
        """Model dùng được cho generateContent, Flash/Flash-Lite lên trước (nhanh, có gói miễn phí)."""
        models, token = [], None
        while True:
            r = self._request("models?pageSize=200" + (f"&pageToken={token}" if token else ""))
            for m in r.get("models", []):
                if "generateContent" in m.get("supportedGenerationMethods", []):
                    models.append(m["name"].removeprefix("models/"))
            token = r.get("nextPageToken")
            if not token:
                break
        return sorted(models, key=model_rank)

    MAX_FALLBACKS = 2

    def _fallbacks(self):
        """Model Flash/Flash-Lite bản ổn định khác, dùng khi model đã chọn quá tải hoặc hết lượt miễn phí."""
        try:
            names = self.list_models()
        except AIError:
            return []
        return [n for n in names if n != self.model and "flash" in n.lower()
                and not model_rank(n)[0]][:self.MAX_FALLBACKS]

    def _generate(self, system, prompt, config):
        if not self.model:
            raise AIError("Chưa chọn model")
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        first_choice = self._sticky or self.model
        try:
            r = self._request(f"models/{first_choice}:generateContent", body)
            self.last_model = first_choice
        except AIError as first:
            if not (first.status in (500, 502, 503, 504) or first.daily):
                raise
            for alt in [m for m in [self.model, *self._fallbacks()] if m != first_choice][:self.MAX_FALLBACKS]:
                try:
                    r = self._request(f"models/{alt}:generateContent", body)
                    self.last_model = alt
                    self._sticky = alt if alt != self.model else None
                    break
                except AIError as exc:
                    if not (exc.status in (500, 502, 503, 504) or exc.daily):
                        raise
            else:
                raise first
        cands = r.get("candidates") or []
        if not cands:
            reason = (r.get("promptFeedback") or {}).get("blockReason", "không có kết quả")
            raise AIError(f"Gemini không trả lời ({reason})")
        parts = (cands[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    def generate_text(self, system, prompt, temperature=0.2):
        return self._generate(system, prompt, {"temperature": temperature})

    def generate_json(self, system, prompt, schema):
        text = self._generate(system, prompt, {"temperature": 0, "responseMimeType": "application/json",
                                               "responseSchema": schema})
        try:
            return json.loads(text)
        except ValueError:
            m = re.search(r"\{.*\}", text, re.S)
            if m:
                return json.loads(m.group(0))
            raise AIError("Gemini trả về JSON không hợp lệ") from None


def model_rank(name):
    """Ưu tiên bản ổn định, Flash (hiểu tiếng Việt tốt hơn) rồi Flash-Lite, phiên bản mới hơn trước."""
    n = name.lower()
    unstable = any(w in n for w in ("preview", "exp", "-tts", "image", "live", "audio", "embedding", "robotics"))
    tier = 1 if "flash-lite" in n else 0 if "flash" in n else 2 if "pro" in n else 3
    version = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
    v = -float(version.group(1)) if version else 0
    return (unstable, tier, v, n)
