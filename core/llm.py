"""Порт модели. Ядро знает только этот интерфейс, а не Ollama или GigaChat."""
from typing import Protocol


class LLMProvider(Protocol):
    # Нужны для метрик эксперимента (стоимость и передача данных третьим лицам)
    tokens_used: int            # сколько токенов потрачено с момента создания
    price_per_1k_tokens: float  # руб. за 1000 токенов
    sends_data_out: bool        # уходят ли тексты клиентов на чужие серверы

    def chat(self, messages: list[dict], temperature: float = 0.0) -> str:
        """messages: [{"role": "system"|"user"|"assistant", "content": "..."}]. Возвращает текст ответа."""
        ...
