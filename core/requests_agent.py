"""Агент обращений: статус ремонта, жалобы и действия с уже созданной записью.
Модель здесь не вызывается: статус берется из базы, а текст ответа на жалобу фиксирован,
чтобы модель не пообещала клиенту возврат денег от имени сервиса."""
import re
from datetime import datetime

from core.dates import human_date
from core.llm import LLMProvider
from core.storage import Storage

SHORT_COMPLAINT_WORDS = 4   # такие короткие обращения моделью не проверяем, сразу просим подробности
MAX_COMPLAINT_TRIES = 3     # после стольких сообщений без сути заканчиваем диалог без регистрации
MAX_TRIES = 2  # после стольких неудачных попыток назвать номер передаем диалог человеку


def status_agent(llm: LLMProvider, storage: Storage, profile: dict, state: dict, text: str, now: datetime):
    """Возвращает (ответ клиенту, закончен ли диалог)."""
    messages = profile["messages"]
    # ponytail: номером заказа считаем любое число из сообщения, которое есть в базе;
    # если номера заказов начнут совпадать с датами в тексте, извлекать номер моделью
    numbers = [int(n) for n in re.findall(r"\d+", text) if len(n) < 10]
    for number in numbers:
        order = storage.get_order(number)
        if order:
            storage.add_record("status_request", {"order": number, "status": order["status"]})  # журнал: на какой заказ ответили
            return messages["order_status"].format(**order), True

    state["tries"] = state.get("tries", 0) + 1
    if state["tries"] > MAX_TRIES:
        storage.add_record("handoff", {"text": text})  # чтобы обещание "передал администратору" было правдой
        return messages["handoff"], True
    state["asking"] = "order"  # по этому полю скрипт эксперимента понимает, что спросил бот
    return messages["order_not_found" if numbers else "ask_order"], False


def complaint_agent(llm: LLMProvider, storage: Storage, profile: dict, state: dict, text: str, now: datetime):
    """Жалобу регистрируем, только когда в ней есть суть: руководителю нечего делать с "все плохо" или с руганью."""
    messages = profile["messages"]
    said = state.setdefault("complaint", [])
    said.append(text)
    full = " ".join(said)
    if len(full.split()) > SHORT_COMPLAINT_WORDS and has_substance(llm, profile, full):
        record_id = storage.add_record("complaint", {"text": full})
        return messages["complaint_done"].format(id=record_id), True
    if len(said) >= MAX_COMPLAINT_TRIES:
        return messages["complaint_unclear"], True
    state["asking"] = "details"  # для скрипта эксперимента: бот просит подробности
    return messages["complaint_details" if len(said) == 1 else "complaint_more"], False


def has_substance(llm: LLMProvider, profile: dict, text: str) -> bool:
    system = profile["prompts"]["complaint_check"].format(business=profile["name"])
    answer = llm.chat([{"role": "system", "content": system}, {"role": "user", "content": text}])
    return answer.strip().lower().startswith("yes")


CANCEL = re.compile(r"отмен|не приду|не смогу|не получится|удали", re.IGNORECASE)
MOVE = re.compile(r"перенес|перенос|перезапи|друг\w+ (?:время|день)|поменя\w+ (?:время|день)", re.IGNORECASE)


def my_booking_agent(llm: LLMProvider, storage: Storage, profile: dict, state: dict, text: str, now: datetime):
    """Клиент уже записан: показать запись, отменить или перенести.
    Работаем только с записями, созданными в этом же чате, иначе любой мог бы отменить чужую запись по номеру."""
    messages = profile["messages"]
    records = [storage.get_record(record_id) for record_id in state.get("bookings", [])]
    active = [record for record in records if record and record.get("status") != "cancelled"]
    if not active:
        # ponytail: запись из другого чата или по телефону не ищем; когда появится вход по номеру телефона, искать по нему
        storage.add_record("handoff", {"text": text})
        return messages["booking_none"], True

    numbers = {int(n) for n in re.findall(r"\d+", text) if len(n) < 10}
    record = next((r for r in active if r["id"] in numbers), active[-1])  # названная по номеру, иначе последняя
    details = dict(record, date_text=human_date(record["date"]))
    # ponytail: намерение определяем по словам, а не моделью; если будет путать, добавить вызов модели
    if MOVE.search(text):
        storage.update_record(record["id"], {"status": "cancelled"})
        reply = messages["booking_move"].format(**details)
        # дальше диалог ведет агент записи: устройство и контакты уже известны, спросит только день и время
        state.update(agent="booking", asking="date", history=[f"Клиент: {text}", f"Администратор: {reply}"],
                     fields={key: value for key, value in record.items() if key not in ("id", "status", "date", "time")})
        return reply, False
    if CANCEL.search(text):
        storage.update_record(record["id"], {"status": "cancelled"})
        return messages["booking_cancel_done"].format(**details), True
    return messages["booking_info"].format(**details), True
