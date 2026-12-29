import json
import urllib.request

class OllamaClient:
    def __init__(self, base_url="http://127.0.0.1:11434"):
        self.base_url = base_url.rstrip("/")

    def available(self):
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=1.5) as response:
                return response.status == 200
        except Exception:
            return False

    def generate(self, model, prompt):
        payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
        request = urllib.request.Request(f"{self.base_url}/api/generate", data=payload,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read().decode("utf-8")).get("response", "")
