"""Проверка классификатора без модели. Запуск из корня: python -m tests.test_classifier"""
from core.classifier import classify, parse_intent
from core.profile import load_profile


class FakeLLM:
    def __init__(self, answer):
        self.answer = answer

    def chat(self, messages, temperature=0.0):
        self.messages = messages
        return self.answer


profile = load_profile("businesses/repair_service.yaml")
intents = profile["intents"]

assert parse_intent("booking", intents) == "booking"
assert parse_intent(" Status.\n", intents) == "status"
assert parse_intent("Тип: complaint", intents) == "complaint"
assert parse_intent("booking или status", intents) is None  # две метки
assert parse_intent("не знаю", intents) is None
assert parse_intent("my_booking", intents) == "my_booking"

llm = FakeLLM("complaint")
assert classify(llm, profile, "верните деньги") == "complaint"
assert "booking:" in llm.messages[0]["content"]  # описания типов попали в промпт
assert llm.messages[1] == {"role": "user", "content": "верните деньги"}
print("ok")
