"""Полный эксперимент: 5 метрик на тестовом наборе eval/test.jsonl.

Запуск из корня проекта:  python -m eval.run_experiment [--provider gigachat --model GigaChat-3-Pro] [--runs 3]
Промпты по этому набору не настраиваем, для настройки есть eval/dev.jsonl.

Клиента изображает скрипт: на вопрос бота он отвечает заготовкой из answers.
Итог диалога проверяется по базе, а не по тексту ответа: в эталоне (expected.outcome) записано,
что должно в ней появиться: запись с верными полями, отказ, ответ о статусе заказа, передача человеку или жалоба."""
import argparse
import json
import statistics
import subprocess
import threading
import time
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

import yaml

from core.orchestrator import Orchestrator
from core.profile import load_profile
from eval.stats import macro_f1, wilson
from providers import make_provider
from storage.sqlite import SQLiteStorage

NOW = datetime(2026, 11, 13, 12, 0)  # пятница; от этой даты в наборе посчитаны "завтра" и "в понедельник"
MAX_TURNS = 10
# Заказы в ремонте, о которых спрашивают диалоги статуса
ORDERS = {1542: ("ноутбук Asus", "в ремонте"), 87: ("кофемашина DeLonghi", "готов к выдаче"),
          2310: ("смартфон Samsung", "ожидает запчасть"), 4021: ("телевизор LG", "на диагностике"),
          3177: ("стиральная машина Bosch", "ожидает согласования"), 905: ("планшет Lenovo", "в ремонте"),
          618: ("ноутбук HP", "готов к выдаче"), 7450: ("часы Garmin", "ожидает запчасть")}
# Какая запись в базе означает итог диалога
OUTCOME_KIND = {"booking": "booking", "refusal": "refusal", "status_request": "status_request",
                "handoff": "handoff", "complaint": "complaint"}

parser = argparse.ArgumentParser()
parser.add_argument("--profile", default="businesses/repair_service.yaml")
parser.add_argument("--data", default="eval/test.jsonl")
parser.add_argument("--provider", help="заменить модель из конфига, например: --provider gigachat --model GigaChat-3-Pro")
parser.add_argument("--model")
parser.add_argument("--runs", type=int, default=1, help="сколько раз прогнать набор, чтобы увидеть разброс")
args = parser.parse_args()

profile = load_profile(args.profile)
if args.provider:  # бизнес-конфиг и промпты те же, меняется только модель
    profile["llm"] = {"provider": args.provider, "model": args.model}
llm = make_provider(profile["llm"])
with open(args.data, encoding="utf-8") as f:
    cases = [json.loads(line) for line in f if line.strip()]


def git(*command: str) -> str:
    try:
        return subprocess.run(["git", *command], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def ollama_details(model: str) -> dict:
    """Тег, квантизация и размер локальной модели: от них зависит воспроизводимость."""
    request = urllib.request.Request("http://127.0.0.1:11434/api/show", data=json.dumps({"model": model}).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read()).get("details", {})


class GpuPower:
    """Средняя мощность видеокарты за прогон по nvidia-smi (раз в полсекунды)."""

    def __init__(self):
        self.samples = []
        try:
            self.process = subprocess.Popen(["nvidia-smi", "--query-gpu=power.draw", "--format=csv,noheader,nounits",
                                             "-lms", "500"], stdout=subprocess.PIPE, text=True)
        except OSError:
            self.process = None
            return
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            try:
                self.samples.append(float(line))
            except ValueError:
                pass

    def stop(self) -> float | None:
        if self.process:
            self.process.terminate()
        return round(statistics.mean(self.samples), 1) if self.samples else None


def outcome_ok(case: dict, storage: SQLiteStorage) -> dict:
    """Сверяет базу после диалога с эталоном. Возвращает проверки, все True означает успех."""
    expected = case["expected"]
    outcome = expected["outcome"]
    bookings = storage.get_records("booking")
    if outcome == "booking":
        record = bookings[0] if bookings else {}
        return {
            "device": any(word in record.get("device", "").lower() for word in expected["device"]),
            "problem": any(word in record.get("problem", "").lower() for word in expected["problem"]),
            "date": record.get("date") == expected["date"],
            "time": record.get("time") == expected["time"],
        }
    if outcome == "none":  # пустая жалоба без сути: регистрировать нечего
        return {"no_record": not storage.get_records("complaint") and not bookings}
    records = storage.get_records(OUTCOME_KIND[outcome])
    checks = {"record": bool(records)}
    if outcome == "refusal":
        checks["no_booking"] = not bookings  # отказал и все равно записал: это не отказ
    if outcome == "status_request":
        checks["order"] = any(record["order"] == expected["order"] for record in records)
    return checks


def run_once() -> tuple[list[dict], list[float]]:
    log, reply_times = [], []
    for number, case in enumerate(cases):
        session_id = str(number)
        # У каждого диалога своя база: это независимые клиенты, и запись одного не должна занимать время другому
        storage = SQLiteStorage(":memory:")
        for order_id, (device, status) in ORDERS.items():
            storage.add_order(order_id, device, status)
        bot = Orchestrator(llm, storage, profile, clock=lambda: NOW)
        text, dialog, predicted, errors = case["text"], [], None, []
        for turn in range(MAX_TURNS):
            start = time.perf_counter()
            try:
                reply = bot.handle(session_id, text)
            except Exception as error:  # сбой модели или сети тоже результат: диалог неуспешен, прогон идет дальше
                errors.append(f"{type(error).__name__}: {error}")
                break
            reply_times.append(time.perf_counter() - start)
            if turn == 0:
                predicted = bot.last_intent
            dialog += [text, reply]
            state = storage.load_session(session_id)
            field = state.get("asking")  # что бот сейчас спрашивает
            if "agent" not in state or field is None or field not in case.get("answers", {}):
                break  # диалог закончен, либо у клиента нет заготовки на этот вопрос
            text = case["answers"][field]
        checks = outcome_ok(case, storage)
        log.append({"id": case["id"], "source": case["source"], "intent": case["intent"], "predicted": predicted,
                    "outcome": case["expected"]["outcome"], "checks": checks, "success": all(checks.values()),
                    "dialog": dialog, "errors": errors,
                    "records": {kind: storage.get_records(kind) for kind in ("booking", "refusal", "status_request", "handoff", "complaint")}})
    return log, reply_times


def percent(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def metrics(log: list[dict], reply_times: list[float]) -> dict:
    n = len(log)
    correct = [entry["predicted"] == entry["intent"] for entry in log]
    lo, hi = wilson(sum(correct), n)
    confusion = {}
    for entry in log:
        row = confusion.setdefault(entry["intent"], {})
        row[str(entry["predicted"])] = row.get(str(entry["predicted"]), 0) + 1
    by_source = {}
    for source in sorted({entry["source"] for entry in log}):
        part = [entry for entry in log if entry["source"] == source]
        booking = [entry for entry in part if entry["outcome"] == "booking"]
        by_source[source] = {"cases": len(part),
                             "intent_accuracy_%": percent(sum(e["predicted"] == e["intent"] for e in part), len(part)),
                             "booking_success_%": percent(sum(e["success"] for e in booking), len(booking)),
                             "outcome_success_%": percent(sum(e["success"] for e in part), len(part))}
    bookings = [entry for entry in log if entry["outcome"] == "booking"]
    fields = {key: percent(sum(entry["checks"][key] for entry in bookings), len(bookings))
              for key in ("device", "problem", "date", "time")}
    outcomes = {outcome: percent(sum(e["success"] for e in log if e["outcome"] == outcome),
                                 sum(e["outcome"] == outcome for e in log))
                for outcome in sorted({entry["outcome"] for entry in log})}
    failed = [entry for entry in log if not entry["success"]]
    ordered = sorted(reply_times)
    return {
        "1_intent_accuracy_%": percent(sum(correct), n),
        "1_intent_ci95_%": [round(100 * lo, 1), round(100 * hi, 1)],
        "1_macro_f1": round(macro_f1([e["intent"] for e in log], [str(e["predicted"]) for e in log]), 3),
        "1_confusion": confusion,
        "2_booking_success_%": percent(sum(entry["success"] for entry in bookings), len(bookings)),
        "2_booking_ci95_%": [round(100 * x, 1) for x in wilson(sum(e["success"] for e in bookings), len(bookings))],
        "2_by_field_%": fields,
        "outcome_success_%": outcomes,
        "outcome_success_all_%": percent(n - len(failed), n),
        # неуспешный итог: виноват классификатор (отправил не к тому агенту) или сам агент
        "failures_by_stage": {"classifier": sum(e["predicted"] != e["intent"] for e in failed),
                              "agent": sum(e["predicted"] == e["intent"] for e in failed)},
        "by_source": by_source,
        "3_avg_reply_time_s": round(statistics.mean(ordered), 2),
        "3_median_reply_time_s": round(statistics.median(ordered), 2),
        "3_p95_reply_time_s": round(statistics.quantiles(ordered, n=20)[-1], 2),
        "3_total_time_s": round(sum(ordered), 1),
    }


def cost(total_seconds: float, n: int, gpu_w: float | None) -> dict:
    """Стоимость 1000 обращений. Облако: по токенам и тарифу. Локально: электричество и амортизация за время работы."""
    if llm.sends_data_out:
        rub = llm.rub_spent
        return {"4_cost_per_1000_requests_rub": None if rub is None else round(rub / n * 1000, 2)}
    assumptions = yaml.safe_load(Path("eval/cost.yaml").read_text(encoding="utf-8"))
    power = (gpu_w or assumptions["gpu_power_w_fallback"]) + assumptions["base_power_w"]
    hours = total_seconds / 3600
    energy = power / 1000 * hours * assumptions["electricity_rub_per_kwh"]
    amortization = assumptions["laptop_price_rub"] / (assumptions["life_years"] * assumptions["hours_per_year"]) * hours
    return {"4_cost_per_1000_requests_rub": round((energy + amortization) / n * 1000, 2),
            "4_cost_details": {"gpu_power_w_measured": gpu_w, "power_w_total": power,
                               "electricity_rub_per_1000": round(energy / n * 1000, 2),
                               "amortization_rub_per_1000": round(amortization / n * 1000, 2),
                               "assumptions": assumptions}}


meta = {
    "model": profile["llm"], "date": datetime.now().isoformat(timespec="minutes"), "data": args.data,
    "cases": len(cases), "sources": dict(Counter(case["source"] for case in cases)),
    "simulated_now": NOW.isoformat(), "temperature": 0,
    # промпты фиксируются коммитом до прогона: dirty означает, что ядро или конфиг правили после коммита
    "git_commit": git("rev-parse", "--short", "HEAD"),
    "git_dirty": bool(git("status", "--porcelain", "core", "businesses", "providers")),
}
if profile["llm"]["provider"] == "ollama":
    meta["ollama"] = ollama_details(profile["llm"]["model"])
    meta["seed"] = 42

start = time.perf_counter()
llm.chat([{"role": "user", "content": "привет"}])  # прогрев: загрузка модели в память не должна попасть в замер
meta["cold_start_s"] = round(time.perf_counter() - start, 2)

runs = []
for run in range(args.runs):
    llm.tokens_used = 0
    if llm.rub_spent is not None:
        llm.rub_spent = 0.0
    gpu = GpuPower() if not llm.sends_data_out else None
    log, reply_times = run_once()
    result = metrics(log, reply_times)
    result.update(cost(result["3_total_time_s"], len(cases), gpu.stop() if gpu else None))
    result["4_tokens_per_request"] = round(llm.tokens_used / len(cases))
    result["5_sends_client_data_out"] = llm.sends_data_out
    runs.append({"results": result, "log": log})
    print(f"Прогон {run + 1}/{args.runs}: тип обращения {result['1_intent_accuracy_%']}%, "
          f"записи {result['2_booking_success_%']}%, итог в базе {result['outcome_success_all_%']}%")

summary = runs[0]["results"]
if args.runs > 1:  # разброс между прогонами: облачная модель и при temperature 0 отвечает не всегда одинаково
    summary = dict(summary, spread={key: [min(r["results"][key] for r in runs), max(r["results"][key] for r in runs)]
                                    for key in ("1_intent_accuracy_%", "2_booking_success_%", "outcome_success_all_%",
                                                "3_median_reply_time_s")})
print(json.dumps({key: value for key, value in summary.items() if key not in ("1_confusion",)}, ensure_ascii=False, indent=2))

for entry in runs[0]["log"]:
    if entry["predicted"] != entry["intent"] or not entry["success"]:
        print(f"\nОШИБКА [{entry['id']}, {entry['source']}]: {entry['dialog'][0] if entry['dialog'] else ''}")
        print(f"  тип: ожидался {entry['intent']}, получен {entry['predicted']}; итог {entry['outcome']}: {entry['checks']}")
        if entry["errors"]:
            print(f"  сбой: {entry['errors']}")
        elif entry["dialog"]:
            print(f"  последний ответ бота: {entry['dialog'][-1]}")

out = Path("eval/results") / f"{profile['llm']['provider']}_{profile['llm']['model'].replace(':', '_')}.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps({"meta": meta, "results": summary, "runs": runs}, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nПодробный журнал: {out}")
