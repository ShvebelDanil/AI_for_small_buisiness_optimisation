"""Агент записи.

Модель вызывается дважды и в обоих случаях делает только то, что умеет надежно:
1. извлекает данные из диалога в JSON;
2. пишет живую часть ответа: вероятную причину поломки, ответы на вопросы клиента.
Что спросить дальше и можно ли записать на это время, решает обычный код.
Телефон и время вида "14:30" код достает из сообщения сам, без модели.
Так 7B-модель не может "забыть" поле, записать на выходной или принять неверный телефон.
В конфиге бизнеса среди booking_fields должны быть поля date и time."""
import json
import re
from datetime import date, datetime

from core.dates import NoSuchDate, calendar, human_date, resolve_date, resolve_time
from core.info import write_reply
from core.llm import LLMProvider
from core.slots import AVAILABILITY, free_slots_text, free_times, is_free, rules, taken_times, window
from core.storage import Storage

DATETIME_FORMAT = "%Y-%m-%d %H:%M"
REFUSAL = re.compile(r"не надо|не нужно|не хочу|не буду|передумал|отмен|отбой|в другой раз|не стоит", re.IGNORECASE)


def booking_agent(llm: LLMProvider, storage: Storage, profile: dict, state: dict, text: str, now: datetime):
    """Возвращает (ответ клиенту, закончен ли диалог)."""
    fields_cfg = profile["booking_fields"]
    messages = profile["messages"]
    history = state.setdefault("history", [])
    known = state.setdefault("fields", {})
    first_turn = not history
    if first_turn:
        # клиент мог назвать устройство в предыдущем вопросе ("сколько стоит починить телефон?")
        history.extend(state.pop("recent", []))
    history.append(f"Клиент: {text}")

    system = profile["prompts"]["booking"].format(
        business=profile["name"],
        now=now.strftime(DATETIME_FORMAT),
        calendar=calendar(now),
        fields="\n".join(f'"{key}": {cfg["describe"]}' for key, cfg in fields_cfg.items()),
    )
    answer = llm.chat([
        {"role": "system", "content": system},
        {"role": "user", "content": "Диалог:\n" + "\n".join(history)},
    ])
    data = parse_json(answer)

    # Отказ подтверждаем словами клиента: на непонятную фразу модель иногда отвечает cancel без причины
    if data.get("cancel") is True and REFUSAL.search(text):
        return messages["booking_cancelled"], True

    required = [key for key, cfg in fields_cfg.items() if "ask" in cfg]
    values = {}  # что клиент назвал в этом сообщении (по мнению модели)
    for key in required:
        quoted = f"{key}_words" not in fields_cfg or filled(data.get(f"{key}_words"))
        if filled(data.get(key)) and quoted:
            values[key] = str(data[key]).strip()

    problem = None  # что не так с названными данными, текст для клиента
    # Поле с пометкой check принимаем, только если модель подтвердила его в служебном поле
    # (например, что названное устройство вообще техника, а не мяч)
    # Модель может и не выделить "куртку" как устройство, но описание поломки при этом есть: отказываем так же
    described_something = any(fields_cfg[key].get("comment") for key in values)
    for key in [key for key in required if fields_cfg[key].get("check")]:
        named = key in values or (key not in known and described_something)
        if named and data.get(fields_cfg[key]["check"]) in (False, "false"):
            # Отказ пишем в базу: так осознанный отказ отличается от сбоя, после которого записи тоже нет
            storage.add_record("refusal", {"reason": f"{key}_invalid", key: values.pop(key, None) or data.get(key), "text": text})
            problem = messages[f"{key}_invalid"]
    rejected = problem is not None
    if rejected:  # описание поломки относилось к отклоненному устройству, для другого устройства оно не годится
        values = {key: value for key, value in values.items() if not fields_cfg[key].get("comment")}
    for key in required:
        if fields_cfg[key].get("validate") != "phone":
            continue
        from_model = values.pop(key, "")
        phone = find_phone(text) or normalize_phone(from_model)
        if phone:
            values[key] = phone
        elif from_model or state.get("expects") == key:
            problem = messages[f"{key}_invalid"]  # номер неполный, либо бот спросил телефон, а в ответе его нет

    # "Когда можно подойти?": модель иногда цитирует этот вопрос как слова о дне или времени.
    # Это не неразборчивая дата, а просьба показать свободное время, поэтому ошибку не выдаем.
    asks_slots = AVAILABILITY.search(text)

    # Время: "14:30" и "в 10" разбирает код, остальное ("полпятого вечера") переводит модель, а мы проверяем формат
    explicit, junk = explicit_time(text)
    by_words = None if junk else resolve_time(str(data.get("time_words") or ""))
    if explicit or by_words:
        values["time"] = explicit or by_words
    elif "time" in values:
        try:
            values["time"] = datetime.strptime(values["time"], "%H:%M").strftime("%H:%M")  # "9:00" -> "09:00"
        except ValueError:
            del values["time"]
    if junk and not explicit:
        values.pop("time", None)  # "12:333333": не угадываем, что имелось в виду
    if "time" not in values and (junk or (filled(data.get("time_words")) and not asks_slots)):
        problem = problem or messages["time_invalid"]

    # День: по словам клиента считает код (модель в этом ошибается), ответ модели берем, только если код не разобрал
    try:
        resolved = resolve_date(str(data.get("date_words") or ""), now)
    except NoSuchDate:
        resolved = None
        values.pop("date", None)  # догадку модели о несуществующем дне не берем
        problem = problem or messages["date_missing"]
    if resolved:
        values["date"] = resolved.isoformat()
    elif "date" in values:
        try:
            values["date"] = date.fromisoformat(values["date"]).isoformat()
        except ValueError:
            del values["date"]
    if "date" not in values and filled(data.get("date_words")) and not asks_slots:
        problem = problem or messages["date_invalid"]

    # Бот спросил поле с пометкой accept_answer (имя), а модель его не выделила: берем ответ клиента как есть.
    # На "Данил, 89991234567" модель иногда возвращает пустое имя.
    expects = state.get("expects")
    if (expects and expects not in values and fields_cfg.get(expects, {}).get("accept_answer")
            and not problem and "?" not in text and not REFUSAL.search(text)):
        answer = re.sub(r"\+?\d[\d\s\-()]{8,}\d", "", text).strip(" ,.;:!-")
        if answer and len(answer) <= 40 and not re.search(r"\d", answer):
            values[expects] = answer

    # Бот спрашивал день или время, а в ответе его нет: объясняем, в каком виде написать, а не повторяем вопрос
    if not problem and expects in ("date", "time") and expects not in values and "?" not in text:
        problem = messages[f"{expects}_hint"]

    # Живая часть ответа нужна, когда клиент о чем-то спросил или впервые описал поломку (поле с пометкой comment).
    # На "запишите меня" комментировать нечего: модель в таких случаях выдумывала, что клиент уже записан.
    described = not rejected and any(fields_cfg[key].get("comment") and key not in known for key in values)
    known.update(values)
    problem = check_visit(known, set(values), profile, now, storage) or problem
    missing = [key for key in required if key not in known]
    if not missing:
        # ponytail: не проверяем, занято ли это время другой записью; добавить проверку слотов, когда появится расписание мастеров
        record_id = storage.add_record("booking", known)
        state.setdefault("bookings", []).append(record_id)  # чтобы этот клиент потом мог отменить или перенести запись
        return messages["booking_done"].format(id=record_id, date_text=human_date(known["date"]), **known), True

    state["asking"] = None if problem else missing[0]  # по этому полю скрипт эксперимента понимает, что спросил бот
    state["expects"] = missing[0]  # какого поля ждем в следующем сообщении, даже если сейчас сообщаем о проблеме
    parts = []
    slots_text = None
    if described or ("?" in text and not asks_slots and not rejected):
        parts.append(write_reply(llm, profile, "booking_reply", "\n".join(history), text))
    if asks_slots:
        # свободное время считает код по базе, модель его не знает
        chosen = date.fromisoformat(known["date"]) if "date" in known else None
        slots_text = free_slots_text(storage, profile, now, day=chosen)
        parts.append(slots_text)
    wants_booking = "date" in known or "time" in known or re.search("запис|запиш", text, re.IGNORECASE)
    if first_turn and not problem and not wants_booking:
        parts.append(messages["offer"])  # клиент описал поломку, но о визите не говорил: запись предлагаем, а не навязываем
    parts.append(problem or fields_cfg[missing[0]]["ask"])
    reply = " ".join(part for part in parts if part)
    # Перечень свободных дней в историю не пишем: модель принимала названные в нем дни за выбор клиента
    history.append("Администратор: " + " ".join(part for part in parts if part and part != slots_text))
    return reply, False


def filled(value) -> bool:
    return value not in (None, "", "null")


def normalize_phone(value: str) -> str | None:
    """Номер в зоне +7 -> "+7XXXXXXXXXX". Пробелы, скобки и дефисы не важны, важно число цифр:
    11 цифр с первой 7 или 8, либо 10 цифр без этой первой цифры."""
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits[0] in "78":
        return "+7" + digits[1:]
    # 10 цифр, начинающиеся с 7 или 8, почти всегда номер с потерянной цифрой ("8912345678"), а не номер без восьмерки
    return "+7" + digits if len(digits) == 10 and digits[0] not in "78" else None


def find_phone(text: str) -> str | None:
    """Ищет номер в сообщении клиента: цифры, между которыми могут стоять пробелы, скобки и дефисы."""
    for candidate in re.findall(r"\+?\d[\d\s\-()]{8,}\d", text):
        phone = normalize_phone(candidate)
        if phone:
            return phone
    return None


def explicit_time(text: str) -> tuple[str | None, bool]:
    """Время, записанное через двоеточие. Возвращает (время "ЧЧ:ММ" или None, было ли что-то похожее на время, но неверное)."""
    junk = False
    for hours, minutes in re.findall(r"(?<![\d:])(\d{1,2}):(\d+)(?![\d:])", text):
        if len(minutes) == 2 and int(hours) < 24 and int(minutes) < 60:
            return f"{int(hours):02d}:{minutes}", junk
        junk = True
    return None, junk


def parse_json(answer: str) -> dict:
    """Модель может обернуть JSON в ```json или добавить текст, поэтому берем кусок от первой { до последней }."""
    try:
        data = json.loads(answer[answer.index("{"): answer.rindex("}") + 1])
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}  # ничего не извлекли: агент просто переспросит


def check_visit(known: dict, fresh: set, profile: dict, now: datetime, storage: Storage) -> str | None:
    """Проверяет день и время визита по правилам сервиса. Что не подошло, удаляет из known и возвращает текст для клиента.
    fresh: поля, названные в этом сообщении. Старое время, которое не подошло к новому дню, убираем молча и спросим заново."""
    if "date" not in known:
        return None
    messages = profile["messages"]
    day, today = date.fromisoformat(known["date"]), now.date()
    date_text = human_date(known["date"])
    hours = window(profile, day)
    horizon = rules(profile)["horizon_days"]

    reason = None
    if day < today:
        reason = messages["past"]
    elif (day - today).days > horizon:
        reason = messages["too_far"].format(days=horizon)
    elif not hours:
        schedule = ", ".join(f"{name} {value or 'выходной'}" for name, value in profile["hours"].items())
        reason = messages["closed_day"].format(date_text=date_text, hours=schedule)
    elif day == today and now.strftime("%H:%M") >= hours[1]:
        reason = messages["today_over"].format(closes=hours[2])
    elif not (free := free_times(storage, profile, day, now)):
        reason = messages["day_full"].format(date_text=date_text)
    if reason:
        del known["date"]
        return reason

    if "time" in known:
        opens, latest, closes = hours
        visit = known["time"]
        in_hours = opens <= visit <= latest
        if not in_hours or (day == today and visit <= now.strftime("%H:%M")):
            del known["time"]
            if "time" not in fresh:
                return None
            return (messages["closed_time"].format(date_text=date_text, opens=opens, latest=latest, closes=closes)
                    if not in_hours else messages["past"])
        if not is_free(visit, taken_times(storage, day), profile):
            del known["time"]
            return messages["slot_taken"].format(date_text=date_text, time=visit, free=", ".join(free))
    return None
