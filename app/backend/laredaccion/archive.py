"""Fotos de la portada: cuándo toca hacerlas y cómo guardarlas."""

from datetime import date, datetime, timedelta, timezone

from . import (
    models,
    photo_match,
    photo_priority,
    ranker,
    serialize,
    storage,
)
from .config import Settings

TZ = models.TZ


def due_slot(
    now: datetime, hours: tuple[int, ...], grace_min: int
) -> datetime | None:
    """Hueco de foto pendiente para `now`, o `None` si no toca.

    Devuelve la última hora de `hours` que ya pasó en Madrid (hoy o, si aún no
    ha llegado ninguna, la última de ayer). Si `now` llega más de `grace_min`
    minutos tarde, esa foto se pierde y devuelve `None`.
    """
    if not hours:
        return None

    local = now.astimezone(TZ)
    today = local.date()
    candidates = [
        _slot_at(today, hour)
        for hour in hours
        if _slot_at(today, hour) <= local
    ]
    if not candidates:
        yesterday = today - timedelta(days=1)
        candidates = [_slot_at(yesterday, hour) for hour in hours]

    slot = max(candidates)
    elapsed = now.astimezone(timezone.utc) - slot.astimezone(timezone.utc)
    if elapsed > timedelta(minutes=grace_min):
        return None
    return slot


def _slot_at(day: date, hour: int) -> datetime:
    """Hora de Madrid con fold=0, para que el cambio de hora no duplique slots."""
    return datetime(day.year, day.month, day.day, hour, tzinfo=TZ)


def take_due_snapshot(conn, settings: Settings, now: datetime) -> bool:
    """Hace la foto del hueco pendiente si aún no existe; dice si la hizo."""
    slot = due_slot(
        now, settings.snapshot_hours, settings.snapshot_grace_min
    )
    if slot is None or storage.has_snapshot(conn, slot):
        return False

    ranked = serialize.feed_items(
        ranker.build_feed(
            conn, settings, "general", now, settings.snapshot_limit, 0
        )
    )
    generic = serialize.generic_images(conn, settings)
    titles = storage.title_versions(
        conn,
        [article.id for story in ranked for article in story.bundle.articles],
    )
    ideologies = {
        source.id: source.ideology
        for source in storage.list_sources(conn, include_removed=True)
    }
    redactions = storage.story_redactions(
        conn, [item.bundle.id for item in ranked]
    )
    photo_entries = photo_priority.get_entries(conn)
    allowed = photo_match.allowed_images(
        conn, [item.bundle for item in ranked], redactions
    )
    stories = [
        serialize.story(
            item,
            generic,
            settings,
            titles,
            ideologies,
            redactions,
            photo_entries=photo_entries,
            photo_limit=photo_priority.FEED_MAX_PHOTOS,
            allowed_images=allowed,
        )
        for item in ranked
    ]
    storage.save_snapshot(conn, slot, now, stories)
    return True
