"""Перевод слов клиента о дне визита в дату.

Проверка на qwen2.5:7b показала: модель верно цитирует клиента ("в воскресенье"),
но ошибается, когда сама подбирает к этому число. Поэтому число считает код,
а ответ модели используется, только если код слова не разобрал ("через неделю")."""
import re
from datetime import date, datetime, timedelta

WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
WEEKDAYS_FULL = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
WEEKDAY_STEMS = ["понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресень"]
MONTH_STEMS = ["январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр"]
# Порядок важен: "послезавтра" содержит "завтра", "позавчера" содержит "вчера".
# Прошедшие дни тоже разбираем, чтобы ответить клиенту "это время уже прошло", а не переспрашивать молча.
RELATIVE = [("послезавтра", 2), ("завтра", 1), ("сегодня", 0), ("позавчера", -2), ("вчера", -1)]


class NoSuchDate(ValueError):
    """Клиент назвал число, которого нет в календаре: "31 ноября", "30 февраля"."""


def resolve_date(words: str, now: datetime) -> date | None:
    """ "завтра", "в понедельник", "17 ноября", "17.11", "17 числа" -> дата. None, если не разобрали."""
    words = words.lower()
    today = now.date()
    for word, shift in RELATIVE:
        if word in words:
            return today + timedelta(days=shift)
    for index, stem in enumerate(WEEKDAY_STEMS):
        if stem in words:
            # названный сегодня же день недели считаем следующей неделей
            return today + timedelta(days=(index - today.weekday()) % 7 or 7)

    match = re.search(r"(\d{1,2})(?:\.(\d{1,2})|\s+([а-я]+))", words)
    if not match:
        return None
    day, month_number, month_word = match.groups()
    if month_number:
        month = int(month_number)
    elif month_word.startswith("числ"):
        month = today.month
    else:
        month = next((i + 1 for i, stem in enumerate(MONTH_STEMS) if month_word.startswith(stem)), None)
    if month is None:  # слово после числа не месяц ("17 штук")
        return None
    try:
        result = date(today.year, month, int(day))
    except ValueError:
        raise NoSuchDate(words) from None
    if result < today:  # дата уже прошла: клиент имеет в виду следующий месяц или год
        result = (date(today.year + (month == 12), month % 12 + 1, int(day)) if month_word and month_word.startswith("числ")
                  else result.replace(year=today.year + 1))
    return result


def resolve_time(words: str) -> str | None:
    """ "в 10", "к 11", "часов в 6 вечера", "в 3 часа дня", "14.30" -> "ЧЧ:ММ". None, если не разобрали
    ("полпятого", "в полдень": такое переводит модель).
    Проверка показала, что на простое "в 10" модель часто возвращает пустое время, поэтому его считает код."""
    match = re.search(r"(?<!\d)(\d{1,2})(?:[:.](\d{2}))?(?!\d)\s*(?:час\w*\s*)?(утра|дня|вечера|ночи)?", words.lower())
    if not match:
        return None
    hour, minute, part = int(match[1]), int(match[2] or 0), match[3]
    if part in ("дня", "вечера") and hour < 12:
        hour += 12
    elif part == "ночи" and hour == 12:
        hour = 0
    elif part is None and 1 <= hour <= 7:
        # ponytail: "в 3" без уточнения считаем тремя часами дня; сервису, который открыт ночью, нужно правило по его часам работы
        hour += 12
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


MONTHS_GENITIVE = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def human_date(iso: str) -> str:
    """ "2026-11-16" -> "16 ноября (понедельник)" для сообщений клиенту."""
    day = date.fromisoformat(iso)
    return f"{day.day} {MONTHS_GENITIVE[day.month - 1]} ({WEEKDAYS_FULL[day.weekday()]})"


def calendar(now: datetime, days: int = 14) -> str:
    """Календарь для промпта."""
    labels = {0: " (сегодня)", 1: " (завтра)", 2: " (послезавтра)"}
    lines = []
    for i in range(days):
        day = now + timedelta(days=i)
        lines.append(f"{day:%Y-%m-%d} {WEEKDAYS_FULL[day.weekday()]}{labels.get(i, '')}")
    return "\n".join(lines)
