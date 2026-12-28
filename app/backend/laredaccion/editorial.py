"""Sección Editorial: todos los editoriales identificados, paginados.

Lee la marca guardada en los artículos descargados. No llama a la IA ni a la red.
"""

from datetime import datetime, timezone

from . import storage


def build_editorials(
    conn,
    limit: int,
    offset: int,
    excluded: frozenset[str] = frozenset(),
) -> dict:
    """Página de editoriales de fuentes activas, sin los medios excluidos."""
    rows, total = storage.editorial_articles(conn, limit, offset, excluded)
    return {
        "items": [
            _item(article, source_name)
            for article, source_name in rows
        ],
        "total": total,
    }


def _item(article, source_name: str) -> dict:
    dates = [article.first_seen]
    if article.published_at is not None:
        dates.append(article.published_at)
    return {
        "id": article.id,
        "title": article.title,
        "source_id": article.source_id,
        "source_name": source_name,
        "url": article.url,
        "first_seen": _iso(article.first_seen),
        "date": _iso(min(dates)),
    }


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()
