"""График сравнения моделей по результатам eval/run_experiment.py.

Запуск из корня проекта:  python -m eval.plot_results
Картинка сохраняется в docs/charts/metrics.png (300 dpi, годится для статьи)."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # без окна, только файл
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

# Файл результатов -> подпись на графике. Цвет закреплен за моделью и одинаков на всех панелях.
MODELS = [
    ("ollama_qwen2.5_7b-instruct.json", "Qwen2.5-7B\n(локально)", "#2a78d6"),
    ("gigachat_GigaChat-3-Pro.json", "GigaChat-3\nPro", "#eb6834"),
    ("gigachat_GigaChat-3-Ultra.json", "GigaChat-3\nUltra", "#1baf7a"),
]
PANELS = [  # ключ метрики, заголовок, формат подписи, ключ 95% интервала (усы на столбце)
    ("1_intent_accuracy_%", "Точность определения\nтипа обращения, %", "{:.0f}%", "1_intent_ci95_%"),
    ("2_booking_success_%", "Доля успешных\nзаписей, %", "{:.1f}%", "2_booking_ci95_%"),
    ("3_median_reply_time_s", "Медиана времени\nответа, с", "{:.2f} с", None),
    ("4_cost_per_1000_requests_rub", "Стоимость 1000\nобращений, руб.", "{:.2f} ₽", None),
]
TEXT, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"

results = [json.loads((Path("eval/results") / name).read_text(encoding="utf-8"))["results"] for name, _, _ in MODELS]
labels = [label for _, label, _ in MODELS]
colors = [color for _, _, color in MODELS]

plt.rcParams.update({"font.size": 9, "text.color": TEXT, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": MUTED})
# первая панель шире: справа от столбцов подписи порогов гипотезы
fig, axes = plt.subplots(1, len(PANELS), figsize=(12, 3.6), gridspec_kw={"width_ratios": [1.45, 1, 1, 1]})

for ax, (key, title, fmt, ci_key) in zip(axes, PANELS):
    values = [r[key] for r in results]
    top = 100 if key.endswith("%") else (max(v or 0 for v in values) * 1.25 or 1)
    ax.bar(range(len(values)), [v or 0 for v in values], width=0.5, color=colors, zorder=2)
    for x, v in enumerate(values):
        tip = v or 0
        if ci_key:  # 95% доверительный интервал: на 100 диалогах он широкий, и это надо видеть
            lo, hi = results[x][ci_key]
            ax.errorbar(x, v, yerr=[[v - lo], [hi - v]], fmt="none", ecolor=TEXT, elinewidth=1, capsize=3, zorder=3)
            tip = hi
        text = "нет цены" if v is None else fmt.format(v).replace(".", ",")  # в русском тексте десятичная запятая
        ax.text(x, tip + top * 0.03, text, ha="center", va="bottom", fontsize=9,
                color=TEXT if v is not None else MUTED)
    if key == "1_intent_accuracy_%":
        # пороги гипотезы: не ниже 80% и не хуже GigaChat-3 Pro больше чем на 10 п.п.
        # (строго гипотеза проверяется интервалом разности в eval/compare.py, линия только для наглядности)
        for level, note in ((80, "порог 80%"), (values[1] - 10, "GigaChat Pro − 10 п.п.")):
            ax.hlines(level, -0.5, 2.3, color=MUTED, linewidth=1, linestyle=(0, (4, 3)), zorder=1)  # линия кончается перед подписью
            ax.text(2.4, level, note, fontsize=7.5, color=MUTED, va="center")
        ax.set_xlim(-0.5, 3.75)  # место справа под подписи порогов, чтобы они не лежали на столбцах
    ax.set_title(title, fontsize=10, color=TEXT, loc="left")
    ax.set_ylim(0, top * 1.12)
    ax.set_xticks(range(len(values)), labels, fontsize=8)
    ax.tick_params(length=0)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:g}".replace(".", ",")))
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)

fig.tight_layout(w_pad=2.5)
out = Path("docs/charts/metrics.png")
out.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(out, dpi=300, facecolor="white")
print(f"График: {out}")
