"""Свободное время для записи: по часам работы и уже созданным записям.

Одна запись занимает один слот (по умолчанию час). Мастер один: два клиента на одно время не записываются."""
import re
from datetime import date, datetime, timedelta

from core.dates import WEEKDAYS, human_date
from core.storage import Storage

# Клиент спрашивает, когда можно прийти
AVAILABILITY = re.compile(r"свободн|окошк|есть (?:ли )?мест|когда можно|на когда|ближайш\w+ (?:время|дат|запис|день|дни)", re.IGNORECASE)

# Правила записи по умолчанию, переопределяются в секции booking конфига бизнеса
DEFAULTS = {"horizon_days": 30, "last_slot_before_close_min": 30, "slot_minutes": 60}


def rules(profile: dict) -> dict:
    return {**DEFAULTS, **profile.get("booking", {})}


def minutes(clock: str) -> int:
    hours, mins = clock.split(":")
    return int(hours) * 60 + int(mins)


def clock(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def window(profile: dict, day: date) -> tuple[str, str, str] | None:
    """Когда в этот день можно записаться: (открытие, последняя запись, закрытие). None, если выходной."""
    hours = profile["hours"][WEEKDAYS[day.weekday()]]
    if not hours:
        return None
    opens, closes = hours.split("-")
    return opens, clock(minutes(closes) - rules(profile)["last_slot_before_close_min"]), closes


def taken_times(storage: Storage, day: date) -> list[str]:
    # ponytail: перебираем все записи; когда их станут тысячи, нужен запрос к базе по дате
    return [record["time"] for record in storage.get_records("booking")
            if record.get("date") == day.isoformat() and record.get("status") != "cancelled"]


def is_free(visit: str, taken: list[str], profile: dict) -> bool:
    """Слот свободен, если ни одна запись не начинается ближе, чем длина слота."""
    return all(abs(minutes(visit) - minutes(other)) >= rules(profile)["slot_minutes"] for other in taken)


def free_times(storage: Storage, profile: dict, day: date, now: datetime) -> list[str]:
    """Свободные времена начала визита в этот день, с шагом в один слот от открытия."""
    hours = window(profile, day)
    if not hours:
        return []
    opens, latest, _ = hours
    taken = taken_times(storage, day)
    earliest = minutes(now.strftime("%H:%M")) if day == now.date() else -1
    grid = range(minutes(opens), minutes(latest) + 1, rules(profile)["slot_minutes"])
    return [clock(start) for start in grid if start > earliest and is_free(clock(start), taken, profile)]


def free_slots_text(storage: Storage, profile: dict, now: datetime, day: date | None = None, days: int = 3) -> str:
    """Ответ на "когда свободно?": ближайшие дни, в которые есть время. Если клиент уже выбрал день, то только этот день."""
    lines = []
    candidates = [day] if day else [now.date() + timedelta(days=shift) for shift in range(rules(profile)["horizon_days"] + 1)]
    for day in candidates:
        times = free_times(storage, profile, day, now)
        if not times:
            continue
        whole_day = len(times) > 1 and not taken_times(storage, day)
        lines.append(f"{human_date(day.isoformat())}: " + (f"с {times[0]} до {times[-1]}" if whole_day else ", ".join(times)))
        if len(lines) == days:
            break
    messages = profile["messages"]
    return messages["free_slots"].format(slots="; ".join(lines)) if lines else messages["no_free_slots"]
