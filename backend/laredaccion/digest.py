"""Resumen diario («lo más importante hoy») generado con la IA.

Decide si toca generarlo según la hora local de Madrid, construye el prompt
a partir del feed general y del personalizado, compone el markdown corto con
las secciones que devuelve la IA y guarda el detalle de medios de cada viñeta.
"""

from collections.abc import Sequence
from datetime import datetime

from . import models, ranker, userdata
from .ai_client import AIClient
from .config import Settings

TZ = models.TZ

_SYSTEM = (
    "Eres el redactor jefe de un resumen diario de prensa española. "
    "Resume en 10–15 viñetas lo más importante del día, en markdown, con "
    "viñetas. Empieza por lo general y después añade una sección «Para ti». "
    "No cites los medios ni su número en el texto de la viñeta: se muestran aparte. "
    "No inventes nada que no esté en los titulares. "
    "Cada viñeta debe indicar en «stories» los números de las historias en "
    "que se basa. "
    'Responde solo con este JSON: {"sections": [{"title": <texto o null>, '
    '"items": [{"text": "<viñeta>", "stories": [<números>]}]}]}'
)


def digest_due(
    now: datetime, digest_hour: int, latest: models.Digest | None
) -> bool:
    """Indica si toca generar el resumen del día local de `now`."""
    local = now.astimezone(TZ)
    if local.hour < digest_hour:
        return False
    if latest is None:
        return True
    return latest.day < local.date()


def build_digest_prompt(
    general: Sequence[models.RankedStory],
    mine: Sequence[models.RankedStory],
) -> tuple[str, str]:
    """Devuelve el mensaje de sistema y el de usuario del resumen."""
    lines = ["Historias generales:"]
    lines.extend(
        _story_line(index, story) for index, story in enumerate(general, 1)
    )
    lines.append("")
    lines.append("Para ti:")
    lines.extend(
        _story_line(index, story)
        for index, story in enumerate(mine, len(general) + 1)
    )
    return _SYSTEM, "\n".join(lines)


def generate_digest(
    conn,
    ai: AIClient,
    settings: Settings,
    now: datetime,
    user_id: int | None = None,
) -> models.Digest:
    """Genera, guarda y devuelve el resumen del día local de `now`."""
    general = ranker.build_feed(
        conn, settings, "general", now, 25, 0, user_id
    )
    mine = ranker.build_feed(
        conn, settings, "para-mi", now, 15, 0, user_id
    )
    stories = [*general, *mine]
    system, user = build_digest_prompt(general, mine)
    data = ai.chat_json("digest", system, user, max_tokens=4000)
    sections = _parse_sections(data)
    text = _sections_markdown(sections)
    detail = _build_detail(sections, stories)
    return userdata.save_digest(
        conn, now.astimezone(TZ).date(), text, detail
    )


def _parse_sections(data) -> list[dict]:
    """Valida las secciones que devuelve la IA."""
    error = ValueError("La IA no devolvió sections válidas")
    if not isinstance(data, dict):
        raise error
    sections = data.get("sections")
    if not isinstance(sections, list) or not sections:
        raise error

    result: list[dict] = []
    for section in sections:
        if not isinstance(section, dict):
            raise error
        title = section.get("title")
        if title is not None and not isinstance(title, str):
            raise error
        items = section.get("items")
        if not isinstance(items, list) or not items:
            raise error
        parsed_items: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                raise error
            text = item.get("text")
            numbers = item.get("stories")
            if not isinstance(text, str) or not text.strip():
                raise error
            if not isinstance(numbers, list):
                raise error
            if any(
                isinstance(number, bool) or not isinstance(number, int)
                for number in numbers
            ):
                raise error
            parsed_items.append({"text": text, "stories": numbers})
        result.append({"title": title, "items": parsed_items})
    return result


def _sections_markdown(sections: Sequence[dict]) -> str:
    """Compone el markdown corto: un título por sección y una viñeta por línea."""
    blocks: list[str] = []
    for section in sections:
        lines: list[str] = []
        if section["title"]:
            lines.append(f"### {section['title']}")
        lines.extend(f"- {item['text']}" for item in section["items"])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _build_detail(
    sections: Sequence[dict], stories: Sequence[models.RankedStory]
) -> list[dict]:
    """Detalle de cada viñeta con un artículo por medio."""
    detail: list[dict] = []
    for section in sections:
        items = [
            {
                "text": item["text"],
                "articles": _item_articles(item["stories"], stories),
            }
            for item in section["items"]
        ]
        detail.append({"title": section["title"], "items": items})
    return detail


def _item_articles(
    numbers: Sequence[int], stories: Sequence[models.RankedStory]
) -> list[dict]:
    """Un artículo por medio de las historias citadas, en su orden."""
    chosen: dict[str, tuple[models.Article, int | None, str]] = {}
    order: list[str] = []
    seen_numbers: set[int] = set()

    for number in numbers:
        if number in seen_numbers:
            continue
        seen_numbers.add(number)
        if not 1 <= number <= len(stories):
            continue

        bundle = stories[number - 1].bundle
        positions = {
            appearance.article_id: appearance.position
            for appearance in bundle.appearances
        }
        for article in bundle.articles:
            source_id = article.source_id
            candidate = (
                article,
                positions.get(article.id),
                bundle.source_names.get(source_id, source_id),
            )
            if source_id not in chosen:
                order.append(source_id)
                chosen[source_id] = candidate
            elif _better(candidate, chosen[source_id]):
                chosen[source_id] = candidate

    return [
        {
            "source_name": chosen[source_id][2],
            "title": chosen[source_id][0].title,
            "summary": chosen[source_id][0].summary,
            "url": chosen[source_id][0].url,
        }
        for source_id in order
    ]


def _better(
    candidate: tuple[models.Article, int | None, str],
    current: tuple[models.Article, int | None, str],
) -> bool:
    """Gana la mejor posición de portada; a igual posición, el más reciente."""
    candidate_rank = _position_rank(candidate[1])
    current_rank = _position_rank(current[1])
    if candidate_rank != current_rank:
        return candidate_rank < current_rank
    return _recency(candidate[0]) > _recency(current[0])


def _position_rank(position: int | None) -> float:
    return float("inf") if position is None else position


def _recency(article: models.Article) -> datetime:
    return article.published_at or article.first_seen


def _story_line(index: int, story: models.RankedStory) -> str:
    bundle = story.bundle
    names: list[str] = []
    seen: set[str] = set()
    for article in bundle.articles:
        if article.source_id in seen:
            continue
        seen.add(article.source_id)
        names.append(
            bundle.source_names.get(article.source_id, article.source_id)
        )
    label = "1 medio" if len(names) == 1 else f"{len(names)} medios"
    if names:
        label += ": " + ", ".join(names)
    return f"{index}. {bundle.title} ({label})"
