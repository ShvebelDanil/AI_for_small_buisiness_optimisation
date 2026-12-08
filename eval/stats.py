"""Статистика для гипотезы: доверительные интервалы и сравнение двух моделей на одних и тех же диалогах.

Гипотеза не-худшести: Qwen уступает GigaChat не более чем на 10 п.п., если верхняя граница
95% доверительного интервала разности точностей (GigaChat минус Qwen) не больше 0,10.
Самопроверка:  python -m eval.stats"""
from math import comb, sqrt

Z = 1.959964  # 95%


def wilson(correct: int, n: int) -> tuple[float, float]:
    """95% интервал Уилсона для доли: в отличие от "p ± 1,96·σ" не вылезает за 100% при точности около 1."""
    if n == 0:
        return 0.0, 1.0
    p = correct / n
    center = (p + Z * Z / (2 * n)) / (1 + Z * Z / n)
    half = Z * sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / (1 + Z * Z / n)
    return max(0.0, center - half), min(1.0, center + half)


def paired_diff_ci(first: list[bool], second: list[bool]) -> tuple[float, float, float]:
    """Разность точностей first - second на одних и тех же диалогах и ее 95% интервал
    (метод 10 Ньюкомба, 1998: интервалы Уилсона с поправкой на связь ответов двух моделей).
    Возвращает (разность, нижняя граница, верхняя граница)."""
    n = len(first)
    a = sum(x and y for x, y in zip(first, second))          # обе правы
    b = sum(x and not y for x, y in zip(first, second))      # права только первая
    c = sum(not x and y for x, y in zip(first, second))      # права только вторая
    d = n - a - b - c
    p1, p2 = (a + b) / n, (a + c) / n
    l1, u1 = wilson(a + b, n)
    l2, u2 = wilson(a + c, n)
    denominator = (a + b) * (c + d) * (a + c) * (b + d)
    phi = (a * d - b * c) / sqrt(denominator) if denominator else 0.0
    delta = p1 - p2
    lower = delta - sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))
    upper = delta + sqrt(max(0.0, (u1 - p1) ** 2 - 2 * phi * (u1 - p1) * (p2 - l2) + (p2 - l2) ** 2))
    return delta, max(-1.0, lower), min(1.0, upper)


def mcnemar(first: list[bool], second: list[bool]) -> float:
    """Точный критерий Мак-Немара: p-value того, что модели вообще различаются.
    Смотрит только на диалоги, где одна модель права, а другая нет."""
    b = sum(x and not y for x, y in zip(first, second))
    c = sum(not x and y for x, y in zip(first, second))
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def macro_f1(true: list[str], predicted: list[str]) -> float:
    """Средняя F1 по классам: точность по одной доле не видна, если модель путает редкий класс."""
    scores = []
    for label in sorted(set(true)):
        tp = sum(t == label and p == label for t, p in zip(true, predicted))
        fp = sum(t != label and p == label for t, p in zip(true, predicted))
        fn = sum(t == label and p != label for t, p in zip(true, predicted))
        scores.append(2 * tp / (2 * tp + fp + fn) if tp else 0.0)
    return sum(scores) / len(scores)


if __name__ == "__main__":
    lo, hi = wilson(96, 100)
    assert 0.90 < lo < 0.91 and 0.98 < hi < 0.99, (lo, hi)  # известное значение: 0,901-0,984
    assert wilson(100, 100)[1] == 1.0
    same = [True] * 90 + [False] * 10
    assert paired_diff_ci(same, same)[0] == 0 and mcnemar(same, same) == 1.0
    # GigaChat прав в 99 из 100, Qwen в 96, расходятся в 3 диалогах в пользу GigaChat
    giga, qwen = [True] * 99 + [False], [True] * 96 + [False] * 4
    delta, lower, upper = paired_diff_ci(giga, qwen)
    assert abs(delta - 0.03) < 1e-9 and lower < 0.03 < upper < 0.10, (delta, lower, upper)
    assert abs(mcnemar(giga, qwen) - 0.25) < 1e-9  # 3 расхождения в одну сторону: 2 * 0,5^3
    flipped = paired_diff_ci(qwen, giga)
    assert abs(flipped[1] + upper) < 1e-9 and abs(flipped[2] + lower) < 1e-9  # симметрия
    assert macro_f1(["a", "a", "b"], ["a", "b", "b"]) == (2 / 3 + 2 / 3) / 2
    print("ok", round(lower, 4), round(upper, 4))
