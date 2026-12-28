"""Resumen semanal de los grupos con más medios, sin IA.

Decide si toca generarlo el domingo a la hora configurada y arma una foto fija
con los grupos de los últimos siete días: titular generado o del primer medio,
número de medios y un artículo por medio.
"""

import sqlite3
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone

from . import models, storage
from .config import Settings

TZ = models.TZ


def weekly_due(
    now: datetime, latest_day: date | None, settings: Settings
) -> datetime | None:
    """Momento del último resumen semanal que falta, o None si está al día.

    El momento es el día y la hora fijados más recientes no posteriores a
    `now` (hora de Madrid). Si el servidor estuvo parado a esa hora, el
    resumen se genera al volver, con la semana que acababa entonces.
    """
    local = now.astimezone(TZ)
    days_back = (local.weekday() - settings.weekly_digest_weekday) % 7
    due = (local - timedelta(days=days_back)).replace(
        hour=settings.weekly_digest_hour, minute=0, second=0, microsecond=0
    )
    if due > local:
        due -= timedelta(days=7)
    if latest_day is not None and latest_day >= due.date():
        return None
    return due


def build_weekly(
    conn: sqlite3.Connection, now: datetime, settings: Settings
) -> list[dict]:
    """Grupos de los últimos 7 días con más medios, como foto fija."""
    since = now - timedelta(days=7)
    rows = conn.execute(
        """
        SELECT s.id, s.title, s.gen_title, s.first_seen,
               (SELECT COUNT(DISTINCT a.source_id) FROM articles a
                WHERE a.story_id = s.id AND NOT (
                  COALESCE(a.kind, '') = 'opinion'
                  OR a.url LIKE '%/opinion/%'
                  OR lower(COALESCE(a.section, '')) LIKE 'opini%'
                )) AS n_sources,
               (SELECT COUNT(*) FROM articles a
                WHERE a.story_id = s.id AND NOT (
                  COALESCE(a.kind, '') = 'opinion'
                  OR a.url LIKE '%/opinion/%'
                  OR lower(COALESCE(a.section, '')) LIKE 'opini%'
                )) AS n_articles
        FROM stories s
        WHERE s.first_seen >= ? AND s.first_seen <= ?
          AND EXISTS (
            SELECT 1 FROM articles a
            WHERE a.story_id = s.id
              AND NOT (
                COALESCE(a.kind, '') = 'opinion'
                OR a.url LIKE '%/opinion/%'
                OR lower(COALESCE(a.section, '')) LIKE 'opini%'
              )
          )
        ORDER BY n_sources DESC, n_articles DESC, s.first_seen ASC, s.id ASC
        """,
        (_iso(since), _iso(now)),
    ).fetchall()
    pool = [row for row in rows if row["n_sources"] >= 2]
    pool = pool[: settings.weekly_digest_size * 4]
    if not pool:
        return []

    articles = _articles_by_story(conn, [row["id"] for row in pool])
    candidates = []
    for row in pool:
        story_articles = articles.get(row["id"], [])
        if story_articles and all(
            models.is_lottery_result_title(article["title"])
            or models.is_front_page_summary_title(article["title"])
            for article in story_articles
        ):
            continue
        candidates.append(row)
        if len(candidates) >= settings.weekly_digest_size:
            break
    return [
        {
            "story_id": row["id"],
            "title": row["gen_title"] or row["title"],
            "generated": bool(row["gen_title"]),
            "n_sources": row["n_sources"],
            "articles": articles.get(row["id"], []),
        }
        for row in candidates
    ]


def _articles_by_story(
    conn: sqlite3.Connection, story_ids: Sequence[int]
) -> dict[int, list[dict]]:
    """Un artículo por medio, el primero visto, y el nombre de cada medio."""
    result: dict[int, list[dict]] = {story_id: [] for story_id in story_ids}
    seen: dict[int, set[str]] = {story_id: set() for story_id in story_ids}
    for chunk in storage._chunks(story_ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT a.story_id, a.source_id, s.name AS source_name,
                   a.title, a.url
            FROM articles a
            JOIN sources s ON s.id = a.source_id
            WHERE a.story_id IN ({placeholders})
              AND NOT (
                COALESCE(a.kind, '') = 'opinion'
                OR a.url LIKE '%/opinion/%'
                OR lower(COALESCE(a.section, '')) LIKE 'opini%'
              )
            ORDER BY a.story_id, a.first_seen, a.id
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            if row["source_id"] in seen[row["story_id"]]:
                continue
            seen[row["story_id"]].add(row["source_id"])
            result[row["story_id"]].append(
                {
                    "source_id": row["source_id"],
                    "source_name": row["source_name"],
                    "title": row["title"],
                    "url": row["url"],
                }
            )
    return result


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()
