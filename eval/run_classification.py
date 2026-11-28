"""Метрика 1: точность определения типа обращения. Заодно среднее время ответа.

Запуск из корня проекта:  python -m eval.run_classification
"""
import argparse
import json
import time

from core.classifier import classify
from core.profile import load_profile
from providers import make_provider

parser = argparse.ArgumentParser()
parser.add_argument("--profile", default="businesses/repair_service.yaml")
parser.add_argument("--data", default="eval/dev.jsonl")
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

correct, seconds = 0, 0.0
for case in cases:
    start = time.perf_counter()
    predicted = classify(llm, profile, case["text"])
    seconds += time.perf_counter() - start
    if predicted == case["intent"]:
        correct += 1
    else:
        print(f"ОШИБКА: ожидалось {case['intent']}, получено {predicted}: {case['text']}")

print(f"\nМодель: {profile['llm']}")
print(f"Точность: {correct}/{len(cases)} = {correct / len(cases):.0%}")
print(f"Среднее время ответа: {seconds / len(cases):.2f} с")
