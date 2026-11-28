"""Ответы "по-человечески": справка о бизнесе для модели и агент общих вопросов."""
import re
from datetime import datetime

from core.dates import MONTH_STEMS, WEEKDAY_STEMS
from core.llm import LLMProvider
from core.slots import AVAILABILITY, free_slots_text
from core.storage import Storage


def reference(profile: dict) -> str:
    """Все, что модели разрешено сообщать клиенту. Собирается из конфига бизнеса."""
    hours = ", ".join(f"{day} {value or 'выходной'}" for day, value in profile.get("hours", {}).items())
    prices = ", ".join(f"{name} {price} руб." for name, price in profile.get("services", {}).items())
    contacts = "".join(f"\n{label}: {profile[key]}." for key, label in (("address", "Адрес"), ("phone", "Телефон")) if key in profile)
    return f"{profile.get('info', '').strip()}{contacts}\nЧасы работы: {hours}.\nЦена диагностики: {prices}."


# Все, кроме латиницы, кириллицы, цифр и обычной пунктуации: qwen иногда срывается на китайский
FOREIGN = re.compile(r"[^\u0000-\u007Fа-яА-ЯёЁ«»—–№₽…“”„]")
# Упоминания дня и времени: "15:00", "5 вечера", "15 марта", "завтра", "в субботу"
VISIT_TIME = re.compile(
    r"\d{1,2}[:.]\d{2}|\d{1,2} (?:час|утра|вечера|" + "|".join(MONTH_STEMS[:4] + MONTH_STEMS[5:]) + r")|завтра|сегодня|"
    + "|".join(WEEKDAY_STEMS), re.IGNORECASE)
GREETING = re.compile(r"^(?:(?:здравствуйте|привет|добрый день|добрый вечер|доброе утро)[!,. ]*)+", re.IGNORECASE)
ASKS_ABOUT_HOURS = re.compile(r"работа|график|выходн|открыт|закрыва", re.IGNORECASE)


def write_reply(llm: LLMProvider, profile: dict, prompt: str, dialog: str, client_text: str) -> str:
    """Свободный текст модели. Перед показом клиенту выбрасываем предложения, которым нельзя доверять."""
    system = profile["prompts"][prompt].format(business=profile["name"], reference=reference(profile))
    answer = llm.chat([{"role": "system", "content": system}, {"role": "user", "content": dialog}]).strip()
    # ponytail: фильтр по словам, а не по смыслу. День и время визита проверяет и называет код,
    # поэтому при записи фразы модели про даты убираем, если клиент не спрашивал о часах работы.
    # Если модель начнет выдумывать что-то еще, нужна проверка ответа второй моделью.
    answer = GREETING.sub("", answer)  # здоровается оркестратор, второе приветствие от модели лишнее
    known_words = (dialog + reference(profile)).lower()
    keep_times = prompt != "booking_reply" or ASKS_ABOUT_HOURS.search(client_text)
    sentences = re.split(r"(?<=[.!?。])\s*(?=\S)", answer)
    return " ".join(
        x.strip() for x in sentences
        if not FOREIGN.search(x) and (keep_times or not VISIT_TIME.search(x))
        and not x.rstrip().endswith("?")  # вопросы клиенту задает код, иначе они дублируются
        # латинское слово, которого не было ни у клиента, ни в справке, почти всегда мусор ("important-контроллер")
        and all(word.lower() in known_words for word in re.findall(r"[A-Za-z]{3,}", x)))


def info_agent(llm: LLMProvider, storage: Storage, profile: dict, state: dict, text: str, now: datetime):
    """Общий вопрос или приветствие: отвечаем по справке и напоминаем, чем можем помочь."""
    if AVAILABILITY.search(text):  # свободное время считает код по базе, модель его не знает
        return f"{free_slots_text(storage, profile, now)} {profile['messages']['can_do']}", True
    return f"{write_reply(llm, profile, 'info', text, text)} {profile['messages']['can_do']}".strip(), True
