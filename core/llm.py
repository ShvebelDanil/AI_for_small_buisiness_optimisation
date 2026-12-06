"""Порт модели. Ядро знает только этот интерфейс, а не Ollama или GigaChat."""
from typing import Protocol


class LLMProvider(Protocol):
    # Нужны для метрик эксперимента (стоимость и передача данных третьим лицам)
    tokens_used: int            # сколько токенов потрачено с момента создания
    rub_spent: float | None     # сколько рублей стоили запросы; None, если у модели нет публичной цены
    sends_data_out: bool        # уходят ли тексты клиентов на чужие серверы

    def chat(self, messages: list[dict], temperature: float = 0.0) -> str:
        """messages: [{"role": "system"|"user"|"assistant", "content": "..."}]. Возвращает текст ответа."""
        ...
