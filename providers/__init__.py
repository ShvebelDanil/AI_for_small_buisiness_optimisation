"""Выбор адаптера модели по секции llm из конфига бизнеса."""
from core.llm import LLMProvider
from providers.gigachat import GigaChatProvider
from providers.ollama import OllamaProvider

PROVIDERS = {"ollama": OllamaProvider, "gigachat": GigaChatProvider}


def make_provider(cfg: dict) -> LLMProvider:
    cfg = dict(cfg)
    return PROVIDERS[cfg.pop("provider")](**cfg)
