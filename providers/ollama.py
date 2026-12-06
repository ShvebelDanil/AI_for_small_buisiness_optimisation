"""Адаптер локальной модели через HTTP API Ollama."""
import json
import urllib.request


class OllamaProvider:
    sends_data_out = False     # тексты клиентов не покидают компьютер сервиса

    def __init__(self, model: str, host: str = "http://127.0.0.1:11434"):
        # не localhost: на Windows Python сначала пробует IPv6 и теряет около 2 секунд на каждом запросе
        self.model = model
        self.url = host.rstrip("/") + "/api/chat"
        self.tokens_used = 0
        self.rub_spent = 0.0  # модель работает на своем железе, за запросы не платим

    def chat(self, messages: list[dict], temperature: float = 0.0) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            # seed фиксирован, чтобы прогоны эксперимента повторялись
            "options": {"temperature": temperature, "seed": 42},
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=300) as response:
            data = json.loads(response.read())
        self.tokens_used += data.get("prompt_eval_count", 0) + data.get("eval_count", 0)
        return data["message"]["content"]
