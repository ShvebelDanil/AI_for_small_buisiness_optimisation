"""Адаптер локальной модели через HTTP API Ollama."""
import json
import sys
import urllib.error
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
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                data = json.loads(response.read())
        except urllib.error.HTTPError as error:
            text = error.read().decode("utf-8", "replace")
            if "repeat limit" in text:
                # Ollama с версии 0.40 обрывает ответ, если модель зациклилась на одном токене.
                # Считаем это пустым ответом: агенты с ним справляются (переспрашивают или пропускают комментарий).
                print(f"Ollama: модель зациклилась, ответ пустой ({text})", file=sys.stderr)
                return ""
            # без текста ошибки от Ollama причину не понять: "HTTP Error 500" ничего не говорит
            raise RuntimeError(f"Ollama {error.code}: {text}") from error
        self.tokens_used += data.get("prompt_eval_count", 0) + data.get("eval_count", 0)
        return data["message"]["content"]
