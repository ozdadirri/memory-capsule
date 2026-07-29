"""Minimal Ollama client (stdlib only)."""
import json
import urllib.error
import urllib.request

from .config import ModelsConfig


class OllamaError(RuntimeError):
    pass


class Ollama:
    def __init__(self, models: ModelsConfig, timeout: int = 600):
        self.base_url = models.base_url.rstrip("/")
        self.models = models
        self.timeout = timeout
        self.api_key = models.resolved_api_key()

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode(),
            headers=self._headers(),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.URLError as e:
            raise OllamaError(f"Ollama unreachable at {self.base_url}: {e}") from e

    def available_models(self) -> list[str]:
        req = urllib.request.Request(f"{self.base_url}/api/tags", headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
        except urllib.error.URLError as e:
            raise OllamaError(f"Ollama unreachable at {self.base_url}: {e}") from e
        return [m["name"] for m in data.get("models", [])]

    def chat(
        self,
        model: str,
        system: str,
        user: str,
        json_mode: bool = False,
        num_ctx: int = 8192,
        temperature: float = 0.2,
    ) -> str:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            # qwen3-style thinking models can burn the whole budget on hidden
            # reasoning and return empty content; force it off.
            "think": False,
            "options": {"temperature": temperature, "num_ctx": num_ctx},
        }
        if json_mode:
            payload["format"] = "json"
        try:
            data = self._post("/api/chat", payload)
        except OllamaError:
            payload.pop("think", None)  # model/server may not accept the flag
            data = self._post("/api/chat", payload)
        content = (data.get("message") or {}).get("content", "")
        if not content:
            raise OllamaError(f"empty response from {model}")
        return content

    def embed(self, texts: list[str]) -> list[list[float]]:
        data = self._post("/api/embed", {"model": self.models.embed, "input": texts})
        embeddings = data.get("embeddings")
        if not embeddings or len(embeddings) != len(texts):
            raise OllamaError("embedding request returned wrong shape")
        return embeddings
