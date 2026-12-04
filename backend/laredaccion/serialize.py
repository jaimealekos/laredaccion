"""Conversión de historias y artículos al formato JSON de la API."""

from datetime import datetime

from . import models, storage
from .config import Settings


def generic_images(conn, settings: Settings) -> set[str]:
    """Imágenes genéricas de la base, calculadas una vez por petición."""
    return storage.generic_images(
        conn,
        settings.generic_image_min_articles,
        storage.GENERIC_IMAGE_WINDOW_DAYS,
    )


def story(ranked: models.RankedStory, generic: set[str]) -> dict:
    """Historia puntuada tal como la devuelve `GET /stories`."""
    bundle = ranked.bundle
    positions = {
        appearance.article_id: appearance.position
        for appearance in bundle.appearances
    }
    articles = [
        article(
            item,
            bundle.source_names.get(item.source_id),
            positions.get(item.id),
            generic,
        )
        for item in bundle.articles
    ]
    return {
        "id": bundle.id,
        "title": bundle.title,
        "score": ranked.score,
        "first_seen": _iso(bundle.first_seen),
        "updated_at": _iso(bundle.updated_at),
        "n_sources": len({a.source_id for a in bundle.articles}),
        "sources": sources(bundle),
        "explanation": [
            {"label": label, "value": value}
            for label, value in ranked.explanation
        ],
        "lead": articles[0] if articles else None,
        "articles": articles,
    }


def sources(bundle: models.StoryBundle) -> list[dict]:
    """Medios de una historia, en el orden en que aparecen sus artículos."""
    result: list[dict] = []
    seen: set[str] = set()
    for item in bundle.articles:
        if item.source_id in seen:
            continue
        seen.add(item.source_id)
        result.append(
            {
                "id": item.source_id,
                "name": bundle.source_names.get(item.source_id, item.source_id),
            }
        )
    return result


def article(
    item: models.Article,
    source_name: str | None,
    position: int | None,
    generic: set[str],
) -> dict:
    """Artículo tal como lo devuelve la API."""
    return {
        "id": item.id,
        "source_id": item.source_id,
        "source_name": source_name or item.source_id,
        "title": item.title,
        "summary": item.summary,
        "url": item.url,
        "image": served_image(item.image, generic),
        "section": item.section,
        "published_at": _iso(item.published_at),
        "first_seen": _iso(item.first_seen),
        "topic": item.topic,
        "topic_label": models.TOPIC_LABELS.get(item.topic)
        if item.topic
        else None,
        "kind": item.kind,
        "kind_label": models.KIND_LABELS.get(item.kind)
        if item.kind
        else None,
        "scope": item.scope,
        "entities": list(item.entities),
        "position": position,
        "story_id": item.story_id,
        "author": item.author,
    }


def served_image(image: str | None, generic: set[str]) -> str | None:
    """Sirve null para imágenes genéricas o que no son URL http(s).

    La CSP solo admite imágenes por https, así que las http se reescriben.
    """
    if image is None or image in generic:
        return None
    lowered = image.lower()
    if lowered.startswith("http://"):
        return "https://" + image[len("http://"):]
    if not lowered.startswith("https://"):
        return None
    return image


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
