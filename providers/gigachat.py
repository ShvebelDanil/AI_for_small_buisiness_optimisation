"""Адаптер GigaChat API (облачная модель Сбера).

Ключ авторизации берется из переменной окружения GIGACHAT_AUTH_KEY, в код и конфиги его не пишем.
Серверы Сбера подписаны сертификатом НУЦ Минцифры, которого нет в Windows и Python,
поэтому корневой сертификат лежит рядом (russian_trusted_root_ca.pem) и доверяем мы ему только здесь."""
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

TOKEN_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://api.giga.chat/v1/chat/completions"
RETRIES = 3

# Руб. за 1000 токенов: (входные, сгенерированные).
# С 1 ноября 2026 Сбер не продает новые пакеты, GigaChat для бизнеса продается на cloud.ru:
# https://cloud.ru/products/evolution-ai-factory/catalog-foundation-models (декабрь 2026, НДС на странице не указан).
# GigaChat-2 там нет, для него цены последних пакетов для физлиц с 01.09.2026 (с НДС, одна цена на все токены):
# Lite 1300 руб. за 20 млн, Pro 1500 руб. за 3 млн, Max 1950 руб. за 3 млн.
# Модели без публичной цены (GigaChat-3-Ultra доступна только бесплатно) в словарь не входят: стоимость не считаем.
PRICES = {
    "GigaChat-2": (0.065, 0.065), "GigaChat-2-Pro": (0.5, 0.5), "GigaChat-2-Max": (0.65, 0.65),
    "GigaChat-3-Pro": (0.07303, 0.17639),
}


class GigaChatProvider:
    sends_data_out = True  # тексты клиентов уходят на серверы Сбера

    def __init__(self, model: str = "GigaChat-2", scope: str = "GIGACHAT_API_PERS"):
        # ключ часто копируют вместе со словом Basic из примера запроса в кабинете
        self.auth_key = os.environ.get("GIGACHAT_AUTH_KEY", "").strip().removeprefix("Basic ").strip()
        if not self.auth_key:
            raise RuntimeError("Задайте переменную окружения GIGACHAT_AUTH_KEY (ключ авторизации из личного кабинета GigaChat API)")
        self.model, self.scope = model, scope
        self.price = PRICES.get(model)
        self.tokens_used = 0
        self.rub_spent = 0.0 if self.price else None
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
        usage = data["usage"]
        self.tokens_used += usage["total_tokens"]
        if self.price:
            self.rub_spent += (usage["prompt_tokens"] * self.price[0] + usage["completion_tokens"] * self.price[1]) / 1000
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
        """Зависший запрос или ошибку сервера (таймаут, 429, 5xx) повторяем: на 100 диалогах один сбой случается.
        Время повтора попадает в замер времени ответа, клиент бы его тоже ждал."""
        request = urllib.request.Request(url, data=body, headers={**headers, "Accept": "application/json"})
        for attempt in range(RETRIES):
            try:
                with urllib.request.urlopen(request, timeout=60, context=self.ssl) as response:
                    return json.loads(response.read())
            except urllib.error.HTTPError as error:
                if error.code != 429 and error.code < 500 or attempt == RETRIES - 1:
                    raise  # неверный ключ или запрос повтор не исправит
            except (TimeoutError, urllib.error.URLError):
                if attempt == RETRIES - 1:
                    raise
            time.sleep(2 ** attempt)
