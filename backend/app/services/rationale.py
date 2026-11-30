"""Пояснения к подбору.

Нейросеть только пересказывает то, что посчитал код: какие курсы выбраны и
сколько пробелов они закрывают. Выбирать курсы и считать числа она не может.
Любой сбой нейросети заменяется шаблонной фразой, подбор от этого не страдает.
"""

import json
import logging
import re
from dataclasses import dataclass

from app.services import dictionary_client
from app.services.llm import LLMUnavailable, get_llm
from app.services.matching import Gap, Pick

log = logging.getLogger(__name__)

MAX_TEXT = 400  # длиннее одно пояснение быть не может


@dataclass
class Facts:
    """Что известно о выбранном курсе: название, вклад и шаги по навыкам."""

    title: str
    contribution: float  # доля 0..1
    steps: list[dict]  # по навыкам: skill, now, target, from, to


def collect_facts(
    picks: list[Pick], titles: dict[str, str], gaps: dict[str, Gap]
) -> list[Facts]:
    """Для каждого выбранного курса собирает факты: какие пробелы он касается."""
    result = []
    for p in picks:
        steps = [
            {
                "skill": r.skill,
                "now": gaps[r.skill].level,
                "target": gaps[r.skill].target,
                "from": r.from_level,
                "to": r.to_level,
            }
            for r in p.course.ranges
            if r.skill in gaps
        ]
        result.append(Facts(titles.get(p.course.id, "курс"), p.contribution, steps))
    return result


def template_text(f: Facts, *, growth: bool = False) -> str:
    """Готовит запасное пояснение из рассчитанных данных."""
    share = round(f.contribution * 100)

    if growth:
        text = f"Покрывает около {share}% пути до целей роста."
    else:
        text = f"Закрывает около {share}% ваших пробелов."

    if f.steps:
        parts = ", ".join(
            f"{step['skill']} (сейчас {step['now']}, цель {step['target']}, "
            f"курс ведёт с {step['from']} до {step['to']})"
            for step in f.steps
        )
        text += f" Навыки: {parts}."

    return text


def build_prompt(
    facts: list[Facts], *, growth: bool = False
) -> tuple[str, str]:
    """Готовит инструкцию и факты для GigaChat."""
    if growth:
        task = "Объясни, как курс поможет приблизиться к следующей ступени навыка."
    else:
        task = "Объясни, какой пробел закрывает курс и чем это полезно."

    system = (
        "Ты помощник, который объясняет сотруднику, почему ему рекомендованы курсы. "
        "Для каждого курса напиши одно или два коротких предложения по-русски. "
        f"{task}\n"
        "Используй только факты из запроса. Не придумывай навыки, цифры и свойства курса, "
        "не упоминай навыки, которых нет в данных этого курса.\n"
        'Ответь только JSON без пояснений: {"items": [{"n": 1, "text": "..."}]}, '
        "где n это номер курса из запроса."
    )

    lines = []
    for number, fact in enumerate(facts, start=1):
        share = round(fact.contribution * 100)

        if growth:
            summary = f"Покрывает около {share}% пути до целей роста."
        else:
            summary = f"Закрывает около {share}% пробелов."

        lines.append(f"Курс {number}: «{fact.title}». {summary}")

        for step in fact.steps:
            lines.append(
                f"  - {step['skill']}: у человека сейчас {step['now']}, "
                f"нужно {step['target']}; курс ведёт с {step['from']} до {step['to']}"
            )

    return system, "\n".join(lines)


def mentions_foreign_skill(
    text: str, f: Facts, known_skills: set[str]
) -> bool:
    """Проверяет, упомянут ли в пояснении посторонний навык."""
    own = {step["skill"] for step in f.steps}
    return any(
        re.search(rf"\b{re.escape(code)}\b", text, re.IGNORECASE)
        for code in known_skills - own
    )


def parse_answer(
    text: str, facts: list[Facts], known_skills: set[str]
) -> dict[int, str]:
    """Достаёт пояснения из ответа. Негодные пункты просто пропускаются:
    для них потом возьмётся шаблон. Ничего не бросает."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return {}
    try:
        items = json.loads(text[start : end + 1])["items"]
    except (ValueError, KeyError, TypeError):
        return {}
    if not isinstance(items, list):
        return {}

    result: dict[int, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        n, body = item.get("n"), item.get("text")
        if not isinstance(n, int) or isinstance(n, bool):
            continue
        if not 1 <= n <= len(facts) or n in result:
            continue
        if not isinstance(body, str) or not body.strip():
            continue
        body = body.strip()[:MAX_TEXT]
        if mentions_foreign_skill(body, facts[n - 1], known_skills):
            continue
        result[n] = body
    return result


def explain(
    picks: list[Pick],
    titles: dict[str, str],
    gaps: dict[str, Gap],
    *,
    known_skills: set[str] | None = None,
    growth: bool = False,
) -> list[str]:
    """Возвращает по одному пояснению на курс в порядке подбора."""
    if not picks:
        return []

    if known_skills is None:
        known_skills = set(dictionary_client.get_dictionary())

    facts = collect_facts(picks, titles, gaps)
    fallback = [template_text(fact, growth=growth) for fact in facts]

    system, user = build_prompt(facts, growth=growth)
    try:
        answer = get_llm().complete(user, system, temperature=0.3, max_tokens=800)
    except LLMUnavailable as error:
        log.warning("пояснения: нейросеть недоступна (%s), взяты шаблоны", error)
        return fallback

    texts = parse_answer(answer, facts, known_skills)
    return [texts.get(n, fallback[n - 1]) for n in range(1, len(facts) + 1)]