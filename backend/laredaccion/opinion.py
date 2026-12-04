"""Sección «Opinión»: artículos de opinión ordenados por relevancia.

Reutiliza lo ya descargado y etiquetado. No hace ninguna llamada a la IA.
"""

import unicodedata
from datetime import datetime, timedelta

import numpy as np

from . import models, ranker, storage
from .config import Settings

_SECONDS_PER_HOUR = 3600.0
_HALF_LIFE_BASE = 0.5
# Peso de la portada y de la actualidad dentro de la nota; el resto es frescura.
_POSITION_WEIGHT = 0.5
_ACTUALITY_WEIGHT = 0.5
# A partir de qué posición de portada se desvanece la ventaja de abrirla.
_POSITION_SCALE = 10.0
# Umbrales medidos para vistas y agrupado: por debajo no hay relación y a
# partir del alto la relación es plena.
_ACTUALITY_FLOOR = 0.45
_ACTUALITY_CEILING = 0.75
# Historias de la Portada que definen «lo que hoy es noticia».
_STORY_SAMPLE = 30


def is_opinion(article: models.Article) -> bool:
    """¿Es un artículo de opinión?

    Lo es si la IA lo etiquetó como tal, si su URL contiene `/opinion/` o si su
    sección empieza por «opini» (sin mayúsculas ni tildes).
    """
    if article.kind == "opinion":
        return True
    if "/opinion/" in article.url:
        return True
    section = _plain(article.section)
    return section.startswith("opini")


def build_opinion(
    conn,
    settings: Settings,
    now: datetime,
    limit: int,
    excluded: frozenset[str] = frozenset(),
) -> list[models.OpinionItem]:
    """Artículos de opinión de la ventana, con nota y variedad por medio.

    `excluded` son los medios que la cuenta ha apagado: sus candidatos no
    entran en la sección.
    """
    if limit <= 0:
        return []

    since = now - timedelta(hours=settings.opinion_window_hours)
    candidates = [
        (article, position)
        for article, position in storage.opinion_candidates(conn, since)
        if is_opinion(article) and article.source_id not in excluded
    ]
    if not candidates:
        return []

    context = _actuality_context(conn, settings, now)
    items = [
        _opinion_item(article, position, settings, now, context)
        for article, position in candidates
    ]
    items.sort(
        key=lambda item: (item.score, item.article.first_seen), reverse=True
    )
    return _diverse(items, settings.opinion_per_source_max, limit)


def _opinion_item(
    article: models.Article,
    position: int | None,
    settings: Settings,
    now: datetime,
    context: list[tuple[np.ndarray, float]],
) -> models.OpinionItem:
    age_h = max(
        0.0, (now - article.first_seen).total_seconds() / _SECONDS_PER_HOUR
    )
    freshness = _HALF_LIFE_BASE ** (
        age_h / settings.half_lives_h["opinion"]
    )
    front = 0.0 if position is None else 1.0 / (1.0 + position / _POSITION_SCALE)
    actuality = _actuality(article, context)
    score = freshness * (
        _POSITION_WEIGHT * front + _ACTUALITY_WEIGHT * actuality
    )
    return models.OpinionItem(
        article=article, position=position, score=score
    )


def _actuality_context(
    conn, settings: Settings, now: datetime
) -> list[tuple[np.ndarray, float]]:
    """Centroides de las historias de Portada y su nota relativa a la primera."""
    ranked = ranker.build_feed(
        conn, settings, "general", now, _STORY_SAMPLE, 0, None
    )
    if not ranked:
        return []
    first_score = ranked[0].score
    if first_score <= 0:
        return []

    context: list[tuple[np.ndarray, float]] = []
    for ranked_story in ranked:
        centroid = _centroid(ranked_story.bundle)
        if centroid is None:
            continue
        context.append((centroid, ranked_story.score / first_score))
    return context


def _centroid(bundle: models.StoryBundle) -> np.ndarray | None:
    vectors = [
        article.embedding
        for article in bundle.articles
        if article.embedding is not None
    ]
    if not vectors:
        return None
    mean = np.mean(np.stack(vectors), axis=0)
    norm = float(np.linalg.norm(mean))
    if norm == 0:
        return None
    return mean / norm


def _actuality(
    article: models.Article, context: list[tuple[np.ndarray, float]]
) -> float:
    """Cuánto trata el artículo de lo que hoy es noticia, entre 0 y 1."""
    if article.embedding is None or not context:
        return 0.0

    best = 0.0
    for centroid, note in context:
        closeness = _clamp01(
            (_cosine(article.embedding, centroid) - _ACTUALITY_FLOOR)
            / (_ACTUALITY_CEILING - _ACTUALITY_FLOOR)
        )
        value = closeness * note
        if value > best:
            best = value
    return best


def _cosine(left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape:
        return 0.0
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denominator == 0:
        return 0.0
    return float(np.dot(left, right) / denominator)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _diverse(
    items: list[models.OpinionItem], per_source: int, limit: int
) -> list[models.OpinionItem]:
    """Recorre la lista y descarta los medios que ya tienen su cupo.

    También descarta el mismo titular del mismo medio publicado con otra URL.
    """
    selected: list[models.OpinionItem] = []
    counts: dict[str, int] = {}
    seen_titles: set[tuple[str, str]] = set()
    for item in items:
        source_id = item.article.source_id
        title_key = (source_id, _plain(item.article.title).strip())
        if counts.get(source_id, 0) >= per_source or title_key in seen_titles:
            continue
        seen_titles.add(title_key)
        counts[source_id] = counts.get(source_id, 0) + 1
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _plain(value: str | None) -> str:
    """Minúsculas y sin tildes."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(
        character for character in decomposed if not unicodedata.combining(character)
    ).lower()
