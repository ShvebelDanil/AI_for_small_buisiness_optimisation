"""Проверка гипотезы: локальная модель уступает облачной не более чем на 10 п.п.

Запуск из корня проекта после двух прогонов eval.run_experiment:
    python -m eval.compare eval/results/ollama_qwen2.5_7b-instruct.json eval/results/gigachat_GigaChat-3-Pro.json
Первый файл: проверяемая модель (Qwen), второй: модель для сравнения (GigaChat).
Ответы сравниваются попарно на одних и тех же диалогах (первый прогон каждого файла)."""
import json
import sys
from pathlib import Path

from eval.stats import mcnemar, paired_diff_ci

MARGIN = 0.10  # допустимое отставание по гипотезе


def load(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in data["runs"][0]["log"]}, data["meta"]["model"]["model"]


def compare(title: str, local: list[bool], cloud: list[bool], name_local: str, name_cloud: str) -> dict:
    delta, lower, upper = paired_diff_ci(cloud, local)  # на сколько облачная модель лучше локальной
    p_value = mcnemar(cloud, local)
    print(f"\n{title} ({len(local)} диалогов)")
    print(f"  {name_local}: {100 * sum(local) / len(local):.1f}%   {name_cloud}: {100 * sum(cloud) / len(cloud):.1f}%")
    print(f"  разность ({name_cloud} - {name_local}): {100 * delta:+.1f} п.п., 95% ДИ [{100 * lower:+.1f}; {100 * upper:+.1f}]")
    print(f"  Мак-Немар: p = {p_value:.3f} ({'различие значимо' if p_value < 0.05 else 'различие незначимо'} при 0,05)")
    verdict = upper <= MARGIN
    print(f"  не-худшесть: верхняя граница {100 * upper:.1f} п.п. {'<=' if verdict else '>'} {100 * MARGIN:.0f} п.п. -> "
          f"{'подтверждается' if verdict else 'не подтверждается'}")
    return {"delta": round(delta, 4), "ci95": [round(lower, 4), round(upper, 4)], "mcnemar_p": round(p_value, 4),
            "non_inferior": verdict}


if __name__ == "__main__":
    (local, name_local), (cloud, name_cloud) = load(sys.argv[1]), load(sys.argv[2])
    ids = [case_id for case_id in local if case_id in cloud]
    if len(ids) != len(local) or len(ids) != len(cloud):
        sys.exit("В файлах разные наборы диалогов: сравнивать можно только прогоны на одном и том же наборе")

    def column(entries: dict, key: str, subset: list[str]) -> list[bool]:
        if key == "intent":
            return [entries[i]["predicted"] == entries[i]["intent"] for i in subset]
        return [entries[i]["success"] for i in subset]

    report = {}
    for source in (None, "real", "synthetic"):
        subset = [i for i in ids if source is None or local[i]["source"] == source]
        label = {"None": "Весь набор", "real": "Реальные обращения", "synthetic": "Синтетические обращения"}[str(source)]
        if not subset:
            continue
        report[str(source)] = {
            "intent": compare(f"{label}: точность определения типа", column(local, "intent", subset),
                              column(cloud, "intent", subset), name_local, name_cloud),
            "outcome": compare(f"{label}: итог в базе совпал с эталоном", column(local, "outcome", subset),
                               column(cloud, "outcome", subset), name_local, name_cloud),
        }
    out = Path("eval/results") / f"compare_{Path(sys.argv[1]).stem}_vs_{Path(sys.argv[2]).stem}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nГипотеза проверяется по первой строке (весь набор, точность определения типа). Отчет: {out}")
    print("На 10 реальных диалогах интервалы очень широкие: эта часть показывает направление, а не доказывает.")
