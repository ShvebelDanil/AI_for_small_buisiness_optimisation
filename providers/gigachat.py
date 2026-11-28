"""Адаптер GigaChat API (облачная модель Сбера).

Ключ авторизации берется из переменной окружения GIGACHAT_AUTH_KEY, в код и конфиги его не пишем.
Серверы Сбера подписаны сертификатом НУЦ Минцифры, которого нет в Windows и Python,
поэтому корневой сертификат лежит рядом (russian_trusted_root_ca.pem) и доверяем мы ему только здесь."""
import json
import os
import ssl
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

TOKEN_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://api.giga.chat/v1/chat/completions"

# Руб. за 1000 токенов по пакетам для физлиц с 01.09.2026 (с НДС):
# Lite 1300 руб. за 20 млн, Pro 1500 руб. за 3 млн, Max 1950 руб. за 3 млн.
# https://developers.sber.ru/docs/ru/gigachat/tariffs/individual-tariffs
PRICES = {"GigaChat-2": 0.065, "GigaChat-2-Pro": 0.5, "GigaChat-2-Max": 0.65}


class GigaChatProvider:
    sends_data_out = True  # тексты клиентов уходят на серверы Сбера

    def __init__(self, model: str = "GigaChat-2", scope: str = "GIGACHAT_API_PERS"):
        self.auth_key = os.environ.get("GIGACHAT_AUTH_KEY")
        if not self.auth_key:
            raise RuntimeError("Задайте переменную окружения GIGACHAT_AUTH_KEY (ключ авторизации из личного кабинета GigaChat API)")
        self.model, self.scope = model, scope
        self.price_per_1k_tokens = PRICES[model]
        self.tokens_used = 0
        self.ssl = ssl.create_default_context(cafile=Path(__file__).with_name("russian_trusted_root_ca.pem"))
        self.token, self.token_expires = None, 0.0

    def chat(self, messages: list[dict], temperature: float = 0.0) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            # GigaChat не принимает ровно 0; при значении меньше 0.001 включается режим одинаковых ответов
            "temperature": max(temperature, 0.0001),
        }
        data = self._post(CHAT_URL, json.dumps(body).encode("utf-8"), {
            "Authorization": f"Bearer {self._access_token()}",
            "Content-Type": "application/json",
        })
        self.tokens_used += data["usage"]["total_tokens"]
        return data["choices"][0]["message"]["content"]

    def _access_token(self) -> str:
        """Токен доступа живет 30 минут, обновляем за минуту до конца."""
        if time.time() > self.token_expires - 60:
            data = self._post(TOKEN_URL, urllib.parse.urlencode({"scope": self.scope}).encode(), {
                "Authorization": f"Basic {self.auth_key}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
            })
            expires = data["expires_at"]
            # в документации единицы не указаны: большое число считаем миллисекундами
            self.token, self.token_expires = data["access_token"], expires / 1000 if expires > 1e11 else expires
        return self.token

    def _post(self, url: str, body: bytes, headers: dict) -> dict:
        request = urllib.request.Request(url, data=body, headers={**headers, "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=120, context=self.ssl) as response:
            return json.loads(response.read())
