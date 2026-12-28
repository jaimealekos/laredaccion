"""Movimiento de las historias: portadas de sus medios en cada medida.

Guarda cuántos medios distintos llevan cada historia en su última portada y
detecta las que suben deprisa respecto a una medida de hace unas horas.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from . import models, ranker
from .config import Settings

_GENERAL_LIMIT = 200
_VIEW_LIMIT = 120
_VIEWS = ("nacional", "internacional", "deportes")
_RETENTION_H = 24
_NOW_MAX_AGE_H = 2
_BEFORE_MIN_AGE_H = 3
_BEFORE_MAX_AGE_H = 6
_MIN_FRONTS_NOW = 5
_MIN_FRONTS_GAIN = 4
_RISE_RATIO_NUM = 8  # 1,6 = 8/5
_RISE_RATIO_DEN = 5


def record(conn, settings: Settings, now: datetime) -> int:
    """Guarda las portadas de las historias seleccionadas y purga lo viejo."""
    entries: list[tuple[int, str, int]] = []
    seen: set[int] = set()
    with ranker.feed_memo():
        feeds = (
            ("general", _GENERAL_LIMIT),
            *((view, _VIEW_LIMIT) for view in _VIEWS),
        )
        for view, limit in feeds:
            for item in ranker.build_feed(conn, settings, view, now, limit, 0):
                bundle = item.bundle
                if bundle.id in seen:
                    continue
                seen.add(bundle.id)
                fronts = len(
                    {
                        appearance.source_id
                        for appearance in bundle.appearances
                        if appearance.position is not None
                    }
                )
                entries.append((bundle.id, now.isoformat(), fronts))
    cutoff = (now - timedelta(hours=_RETENTION_H)).isoformat()
    with conn:
        for story_id, at, fronts in entries:
            conn.execute(
                """
                INSERT INTO story_movement (story_id, at, fronts)
                VALUES (?, ?, ?)
                ON CONFLICT(story_id, at) DO UPDATE SET fronts = excluded.fronts
                """,
                (story_id, at, fronts),
            )
        conn.execute("DELETE FROM story_movement WHERE at < ?", (cutoff,))
    return len(entries)


def rising(
    conn,
    bundles: Sequence[models.StoryBundle],
    now: datetime,
) -> dict[int, tuple[int, int, datetime]]:
    """Historias que suben deprisa: (portadas ahora, antes, hora de ahora)."""
    ids = sorted({bundle.id for bundle in bundles})
    if not ids:
        return {}
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT story_id, at, fronts FROM story_movement
        WHERE story_id IN ({placeholders}) AND at >= ?
        ORDER BY story_id, at DESC
        """,
        (*ids, (now - timedelta(hours=_BEFORE_MAX_AGE_H)).isoformat()),
    ).fetchall()
    by_story: dict[int, list[tuple[datetime, int]]] = {}
    for row in rows:
        by_story.setdefault(row["story_id"], []).append(
            (datetime.fromisoformat(row["at"]), int(row["fronts"]))
        )
    result: dict[int, tuple[int, int, datetime]] = {}
    for story_id, measures in by_story.items():
        now_at, now_fronts = measures[0]
        age = now - now_at
        if not timedelta(0) <= age < timedelta(hours=_NOW_MAX_AGE_H):
            continue
        before_fronts = None
        for at, fronts in measures[1:]:
            before_age = now - at
            if (
                timedelta(hours=_BEFORE_MIN_AGE_H)
                <= before_age
                <= timedelta(hours=_BEFORE_MAX_AGE_H)
            ):
                before_fronts = fronts
                break
        if before_fronts is None:
            continue
        if now_fronts < _MIN_FRONTS_NOW:
            continue
        if now_fronts - before_fronts < _MIN_FRONTS_GAIN:
            continue
        if now_fronts * _RISE_RATIO_DEN < before_fronts * _RISE_RATIO_NUM:
            continue
        result[story_id] = (now_fronts, before_fronts, now_at)
    return result
