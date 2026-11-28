"""Агент-классификатор: определяет тип обращения по тексту клиента."""
import re

from core.llm import LLMProvider


def classify(llm: LLMProvider, profile: dict, text: str, has_booking: bool = False) -> str | None:
    """has_booking: клиент уже записан. Без этой подсказки "что с моей записью?" не отличить от вопроса о ремонте."""
    intents = profile["intents"]
    system = profile["prompts"]["classifier"].format(
        business=profile["name"],
        intents="\n".join(f"- {key}: {desc}" for key, desc in intents.items()),
    )
    answer = llm.chat([
        {"role": "system", "content": system},
        {"role": "user", "content": text + ("\n\n" + profile["prompts"]["classifier_has_booking"] if has_booking else "")},
    ])
    return parse_intent(answer, intents)


def parse_intent(answer: str, intents) -> str | None:
    """Ровно одна метка в ответе, иначе None (в метриках это считается ошибкой)."""
    words = set(re.findall(r"[a-z_]+", answer.lower()))  # целые слова: "my_booking" не должно считаться еще и за "booking"
    found = [key for key in intents if key in words]
    return found[0] if len(found) == 1 else None
