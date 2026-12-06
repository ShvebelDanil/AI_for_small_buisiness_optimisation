"""Полный эксперимент: 5 метрик на тестовом наборе eval/test.jsonl.

Запуск из корня проекта:  python -m eval.run_experiment
Промпты по этому набору не настраиваем, для настройки есть eval/dev.jsonl.

Клиента в диалоге записи изображает скрипт: на вопрос бота о поле он отвечает заготовкой
из answers. Запись успешна, если она создана и в ней верные устройство, неисправность, дата и время."""
import argparse
import json
import time
from datetime import datetime
from pathlib import Path

from core.classifier import classify
from core.orchestrator import Orchestrator
from core.profile import load_profile
from providers import make_provider
from storage.sqlite import SQLiteStorage

NOW = datetime(2026, 11, 13, 12, 0)  # пятница; от этой даты в наборе посчитаны "завтра" и "в понедельник"
MAX_TURNS = 10

parser = argparse.ArgumentParser()
parser.add_argument("--profile", default="businesses/repair_service.yaml")
parser.add_argument("--data", default="eval/test.jsonl")
parser.add_argument("--provider", help="заменить модель из конфига, например: --provider gigachat --model GigaChat-2")
parser.add_argument("--model")
args = parser.parse_args()

profile = load_profile(args.profile)
if args.provider:  # бизнес-конфиг и промпты те же, меняется только модель
    profile["llm"] = {"provider": args.provider, "model": args.model}
llm = make_provider(profile["llm"])
with open(args.data, encoding="utf-8") as f:
    cases = [json.loads(line) for line in f if line.strip()]

llm.chat([{"role": "user", "content": "привет"}])  # прогрев: загрузка модели в память не должна попасть в замер
llm.tokens_used = 0
if llm.rub_spent is not None:
    llm.rub_spent = 0.0


def has_any(value: str, keywords: list[str]) -> bool:
    return any(word in value.lower() for word in keywords)


intent_ok, bookings_ok, reply_times, log = 0, 0, [], []
field_ok = dict.fromkeys(("device", "problem", "date", "time"), 0)
booking_cases = [case for case in cases if "expected" in case]

for number, case in enumerate(cases):
    session_id = str(number)
    predicted = classify(llm, profile, case["text"])
    intent_ok += predicted == case["intent"]
    entry = {"text": case["text"], "intent": case["intent"], "predicted": predicted, "dialog": []}

    # У каждого диалога своя пустая база: это независимые клиенты, и запись одного не должна занимать время другому
    storage = SQLiteStorage(":memory:")
    bot = Orchestrator(llm, storage, profile, clock=lambda: NOW)
    text = case["text"]
    for _ in range(MAX_TURNS):
        start = time.perf_counter()
        reply = bot.handle(session_id, text)
        reply_times.append(time.perf_counter() - start)
        entry["dialog"] += [text, reply]
        state = storage.load_session(session_id)
        field = state.get("asking")  # какое поле записи бот сейчас спрашивает
        if "agent" not in state or field is None or "answers" not in case:
            break  # диалог закончен, либо бот сказал то, на что у клиента нет заготовки
        text = case["answers"][field]

    if "expected" in case:
        records = storage.get_records("booking")
        record = records[0] if records else {}
        expected = case["expected"]
        checks = {
            "device": has_any(record.get("device", ""), expected["device"]),
            "problem": has_any(record.get("problem", ""), expected["problem"]),
            "date": record.get("date") == expected["date"],
            "time": record.get("time") == expected["time"],
        }
        for key, ok in checks.items():
            field_ok[key] += ok
        entry.update(record=record, checks=checks)
        bookings_ok += all(checks.values())
    log.append(entry)

n = len(cases)
tokens_per_request = llm.tokens_used / n
results = {
    "model": profile["llm"],
    "cases": n,
    "1_intent_accuracy_%": round(100 * intent_ok / n, 1),
    "2_booking_success_%": round(100 * bookings_ok / len(booking_cases), 1),
    "2_by_field_%": {key: round(100 * ok / len(booking_cases), 1) for key, ok in field_ok.items()},
    "3_avg_reply_time_s": round(sum(reply_times) / len(reply_times), 2),
    # None: у модели нет публичной цены, стоимость посчитать нельзя
    "4_cost_per_1000_requests_rub": None if llm.rub_spent is None else round(llm.rub_spent / n * 1000, 2),
    "4_tokens_per_request": round(tokens_per_request),
    "5_sends_client_data_out": llm.sends_data_out,
}
print(json.dumps(results, ensure_ascii=False, indent=2))

for entry in log:
    failed_booking = "checks" in entry and not all(entry["checks"].values())
    if entry["predicted"] != entry["intent"] or failed_booking:
        print(f"\nОШИБКА: {entry['text']}\n  тип: ожидался {entry['intent']}, получен {entry['predicted']}")
        if failed_booking:
            print(f"  запись: {entry['record']}\n  проверки: {entry['checks']}\n  последний ответ бота: {entry['dialog'][-1]}")

out = Path("eval/results") / f"{profile['llm']['provider']}_{profile['llm']['model'].replace(':', '_')}.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps({"results": results, "log": log}, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nПодробный журнал: {out}")
