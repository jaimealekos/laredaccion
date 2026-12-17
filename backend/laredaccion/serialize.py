"""Conversión de historias y artículos al formato JSON de la API."""

from collections.abc import Mapping, Sequence
from datetime import datetime

from . import models, ranker, storage, summaries
from .config import Settings


def generic_images(conn, settings: Settings) -> set[str]:
    """Imágenes genéricas de la base, calculadas una vez por petición."""
    return storage.generic_images(
        conn,
        settings.generic_image_min_articles,
        storage.GENERIC_IMAGE_WINDOW_DAYS,
    )


def story(
    ranked: models.RankedStory,
    generic: set[str],
    settings: Settings | None = None,
    titles: Mapping[int, Sequence[dict]] | None = None,
    ideologies: Mapping[str, str | None] | None = None,
    redactions: Mapping[int, models.StoryRedaction] | None = None,
) -> dict:
    """Historia puntuada tal como la devuelve `GET /stories`."""
    bundle = ranked.bundle
    titles = titles or {}
    ideologies = ideologies or {}
    positions = {
        appearance.article_id: appearance.position
        for appearance in bundle.appearances
    }
    source_first_seen = ranker.source_times(bundle)
    articles = [
        article(
            item,
            bundle.source_names.get(item.source_id),
            positions.get(item.id),
            generic,
            versions=titles.get(item.id),
            source_first_seen=source_first_seen.get(item.source_id),
            ideology=ideologies.get(item.source_id),
        )
        for item in bundle.articles
    ]
    payload = {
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
        "summary": summaries.best_summary(bundle.articles),
        "generated_title": (
            {
                "text": bundle.generated_title,
                "generated_at": _iso(bundle.generated_at),
            }
            if bundle.generated_title
            else None
        ),
    }
    redaction = (redactions or {}).get(bundle.id)
    if (
        redaction is not None
        and redaction.state == "lista"
        and redaction.headline
        and redaction.standfirst
        and redaction.paragraphs
    ):
        payload["redaccion"] = {
            "headline": redaction.headline,
            "standfirst": redaction.standfirst,
            "paragraphs": list(redaction.paragraphs),
            "sources": [
                {"source_id": source.source_id, "name": source.source_name}
                for source in redaction.sources
            ],
            "created_at": _iso(redaction.created_at),
            "updated_at": _iso(redaction.updated_at),
        }
    if settings is not None:
        payload["cadence_min"] = settings.cadence_min
    return payload


def coverage(
    bundle: models.StoryBundle,
    sources: Sequence[models.SourceRow],
    category: str,
) -> list[dict]:
    """Medios presentes y ausentes por línea ideológica en una historia."""
    ideology_by_id = {source.id: source.ideology for source in sources}
    story_sources = {item.source_id for item in bundle.articles}
    present: dict[str | None, list[dict]] = {}
    for source_id in story_sources:
        line = ideology_by_id.get(source_id)
        present.setdefault(line, []).append(
            {
                "source_id": source_id,
                "source_name": bundle.source_names.get(source_id, source_id),
            }
        )
    absent: dict[str | None, list[dict]] = {}
    for source in sources:
        if (
            source.id in story_sources
            or not source.enabled
            or source.removed
            or source.category != category
        ):
            continue
        absent.setdefault(source.ideology, []).append(
            {"source_id": source.id, "source_name": source.name}
        )

    lines = list(models.IDEOLOGIES)
    lines.append(None)
    result: list[dict] = []
    for line in lines:
        line_present = sorted(
            present.get(line, []), key=lambda item: item["source_name"]
        )
        line_absent = sorted(
            absent.get(line, []), key=lambda item: item["source_name"]
        )
        if not line_present and not line_absent:
            continue
        result.append(
            {
                "ideology": line,
                "label": models.IDEOLOGIES[line]
                if line is not None
                else models.UNASSIGNED_IDEOLOGY_LABEL,
                "present": line_present,
                "absent": line_absent,
            }
        )
    return result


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
    versions: Sequence[dict] | None = None,
    source_first_seen: datetime | None = None,
    ideology: str | None = None,
) -> dict:
    """Artículo tal como lo devuelve la API."""
    history = list(versions or [])
    changed = len(history) > 1
    payload = {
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
        "source_first_seen": _iso(source_first_seen or item.first_seen),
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
        "ideology": ideology,
        "title_changed": changed,
    }
    if changed:
        payload["title_versions"] = [
            {"title": version["title"], "seen_at": _iso(version["seen_at"])}
            for version in history
        ]
    return payload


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
