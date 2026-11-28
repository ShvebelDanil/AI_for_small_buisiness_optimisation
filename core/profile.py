"""Профиль бизнеса: всё, что отличает один сервис от другого, лежит в YAML."""
import yaml

REQUIRED = ("name", "llm", "intents", "prompts")


def load_profile(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        profile = yaml.safe_load(f)
    missing = [k for k in REQUIRED if k not in profile]
    if missing:
        raise ValueError(f"{path}: нет обязательных полей: {missing}")
    return profile
