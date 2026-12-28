"""Puntuación con IA de la trascendencia pública de las historias.

Pide una nota entera de 0 a 10 por historia, con un solo titular y en lotes,
y la guarda en la base para que el ranker la use en la nota del feed.
"""

import logging
import math
from collections.abc import Mapping
from datetime import datetime, timedelta

from . import models, ranker, storage
from .ai_client import AIError
from .config import Settings

_LOGGER = logging.getLogger(__name__)

_VIEWS = ("general", "nacional", "internacional")
_VIEW_LIMIT = 120
_MAX_PER_CYCLE = 200
_GENERAL_LIMIT = 2000
_BATCH_SIZE = 40
_RECHECK_H = 6
_RECENT_H = 24
_MAX_HEADLINE_CHARS = 150
_MIN_NOTE = 0
_MAX_NOTE = 10

_SYSTEM_PROMPT = (
    "Puntúas la trascendencia pública de noticias para la portada de un "
    "diario generalista español. Para cada titular, una nota entera de 0 a "
    "10 según el hecho, no según lo llamativo del titular:\n"
    "9-10 cambia la vida política, económica o social del país o del mundo; "
    "7-8 consecuencias serias para mucha gente, decisiones de gobiernos, "
    "parlamentos o altos tribunales, catástrofes; "
    "5-6 relevante a escala nacional; 3-4 interés de sección, alcance local "
    "o sectorial; 1-2 anécdota, suceso menor, famoseo, fichaje, curiosidad; "
    "0 servicio, tiempo por ciudades, horóscopo, sorteos, consejos o "
    "publicidad.\n"
    "Usa toda la escala; no premies ni castigues a ningún partido. Responde "
    'solo JSON: {"notas": {"<id>": nota, ...}} con todos los ids.'
)


def score_pending(
    conn, ai, settings: Settings, now: datetime
) -> int:
    """Puntúa las historias pendientes y devuelve cuántas notas guardó."""
    if ai is None or getattr(ai, "ready", True) is False:
        return 0
    candidates = _candidates(conn, settings, now)
    if not candidates:
        return 0

    notes: dict[int, float] = {}
    for start in range(0, len(candidates), _BATCH_SIZE):
        batch = candidates[start : start + _BATCH_SIZE]
        user = "\n".join(
            f"{index}: {_headline(item.bundle, now)}"
            for index, item in enumerate(batch)
        )
        try:
            data = ai.chat_json("relevancia", _SYSTEM_PROMPT, user)
        except AIError as exc:
            _LOGGER.warning(
                "Relevancia: la IA falló (%s); las historias se "
                "reintentarán en otro ciclo",
                exc,
            )
            break
        parsed = _parse_notes(data, len(batch))
        if len(parsed) < len(batch):
            _LOGGER.warning(
                "Relevancia: la IA dejó %d de %d historias sin nota válida; "
                "se reintentarán en otro ciclo",
                len(batch) - len(parsed),
                len(batch),
            )
        for index, note in parsed.items():
            notes[batch[index].bundle.id] = note

    if not notes:
        return 0
    storage.save_relevance(conn, notes, now)
    return len(notes)


def _candidates(conn, settings: Settings, now: datetime) -> list:
    """Historias pendientes de nota, primero las que no tienen ninguna."""
    seen: set[int] = set()
    pending: list = []
    with ranker.feed_memo():
        for view_key in _VIEWS:
            for item in ranker.build_feed(
                conn, settings, view_key, now, _VIEW_LIMIT, 0
            ):
                story_id = item.bundle.id
                if story_id in seen:
                    continue
                seen.add(story_id)
                if _needs_score(item.bundle, now):
                    pending.append(item)
    without_note = [
        item for item in pending if item.bundle.relevance is None
    ]
    with_note = [
        item for item in pending if item.bundle.relevance is not None
    ]
    chosen = (without_note + with_note)[:_MAX_PER_CYCLE]
    if len(chosen) < _MAX_PER_CYCLE:
        since = now - timedelta(hours=_RECENT_H)
        with ranker.feed_memo():
            for item in ranker.build_feed(
                conn, settings, "general", now, _GENERAL_LIMIT, 0
            ):
                if len(chosen) >= _MAX_PER_CYCLE:
                    break
                bundle = item.bundle
                if bundle.id in seen:
                    continue
                if bundle.relevance is not None:
                    continue
                if not since <= bundle.first_seen <= now:
                    continue
                seen.add(bundle.id)
                chosen.append(item)
    return chosen


def _needs_score(bundle: models.StoryBundle, now: datetime) -> bool:
    """¿Le falta nota o tiene nota vieja y algún artículo nuevo?"""
    if bundle.relevance is None:
        return True
    if bundle.relevance_at is None:
        return False
    if now - bundle.relevance_at <= timedelta(hours=_RECHECK_H):
        return False
    return any(
        article.first_seen > bundle.relevance_at
        for article in bundle.articles
    )


def _headline(bundle: models.StoryBundle, now: datetime) -> str:
    """Titular a puntuar: el mejor colocado en portada en las últimas 24 h.

    Si no hay ninguno con puesto, el artículo más reciente. Se recorta a
    150 caracteres.
    """
    if not bundle.articles:
        return ""
    since = now - timedelta(hours=_RECENT_H)
    recent = [
        article
        for article in bundle.articles
        if since <= article.first_seen <= now
    ]
    positions: dict[int, int] = {
        appearance.article_id: appearance.position
        for appearance in bundle.appearances
        if appearance.position is not None
    }
    placed = [
        (positions[article.id], article)
        for article in recent
        if article.id in positions
    ]
    if placed:
        _position, article = min(
            placed,
            key=lambda item: (
                item[0],
                -item[1].first_seen.timestamp(),
                item[1].id,
            ),
        )
    else:
        article = max(
            bundle.articles, key=lambda item: (item.first_seen, item.id)
        )
    return article.title[:_MAX_HEADLINE_CHARS]


def _parse_notes(data, count: int) -> dict[int, float]:
    """Notas válidas por índice de lote; ignora lo demás."""
    result: dict[int, float] = {}
    if not isinstance(data, Mapping):
        return result
    raw = data.get("notas")
    if not isinstance(raw, Mapping):
        return result
    for key, value in raw.items():
        index = _index(key)
        if index is None or index < 0 or index >= count:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if not math.isfinite(value):
            continue
        if not _MIN_NOTE <= value <= _MAX_NOTE:
            continue
        result[index] = float(value)
    return result


def _index(key) -> int | None:
    if isinstance(key, bool):
        return None
    if isinstance(key, int):
        return key
    if isinstance(key, str) and key.isdecimal():
        return int(key)
    return None
