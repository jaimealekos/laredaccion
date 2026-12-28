"""«Lo que casi nadie cuenta» y «El termómetro».

Agrupa las historias que quedan fuera de la Portada y las que la izquierda y la
derecha tratan de forma desigual, siempre sin red ni IA.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from . import (
    models,
    photo_match,
    photo_priority,
    ranker,
    serialize,
    storage,
)
from .config import Settings

_GENERAL_LIMIT = 2000
_FRONT_PREFIX = 40
_MIN_RELEVANCE = 7.0
_RECENT_H = 24
_MAX_SOURCES = 2
_MAX_LITTLE_COVERED = 4
# Titular que es una sola cita, de principio a fin: declaración, no hecho.
_ONLY_QUOTE = re.compile(r'(?:"[^"]+"|“[^”]+”|«[^»]+»|‘[^’]+’|\'[^\']+\')\.?')

_THERMOMETER_LIMIT = 500
_MIN_BLOCK_SOURCES = 4
# Con 4, el bloque pequeño (10 medios frente a 15) casi nunca llegaba.
_MIN_STORY_SOURCES = 3
_MIN_DIFFERENCE = 0.25
_MAX_THERMOMETER = 6
_BLOCKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("izquierda", ("izquierda", "centroizquierda")),
    ("centro", ("centro",)),
    ("derecha", ("centroderecha", "derecha")),
)
_BLOCK_OF = {
    ideology: block
    for block, ideologies in _BLOCKS
    for ideology in ideologies
}


def little_covered(
    conn,
    settings: Settings,
    now: datetime,
    excluded: frozenset[str],
    source_orders: Mapping[str, Sequence[str]] | None,
) -> list[models.RankedStory]:
    """Las primeras candidatas que, según la IA, cuentan un hecho nuevo."""
    items = candidates(conn, settings, now, excluded, source_orders)
    marks = storage.fact_marks(conn, [item.bundle.id for item in items])
    return [item for item in items if marks.get(item.bundle.id)][
        :_MAX_LITTLE_COVERED
    ]


def candidates(
    conn,
    settings: Settings,
    now: datetime,
    excluded: frozenset[str] = frozenset(),
    source_orders: Mapping[str, Sequence[str]] | None = None,
) -> list[models.RankedStory]:
    """Historias poco contadas: fuera de la Portada, con nota y recientes."""
    feed = ranker.build_feed(
        conn,
        settings,
        "general",
        now,
        _GENERAL_LIMIT,
        0,
        excluded=excluded,
        source_orders=source_orders,
    )
    since = now - timedelta(hours=_RECENT_H)
    chosen = []
    for item in feed[_FRONT_PREFIX:]:
        bundle = item.bundle
        if bundle.relevance is None or bundle.relevance < _MIN_RELEVANCE:
            continue
        if not since <= bundle.first_seen <= now:
            continue
        # Todos los medios de la historia, también los que la cuenta excluye.
        if len(ranker.source_times(bundle)) > _MAX_SOURCES:
            continue
        if ranker._is_sports(bundle):
            continue
        if _ONLY_QUOTE.fullmatch(bundle.title.strip()):
            continue
        chosen.append(item)
    chosen.sort(
        key=lambda item: (item.bundle.relevance, item.bundle.updated_at),
        reverse=True,
    )
    return chosen


def _counted_sources(conn) -> dict[str, str]:
    """Medios que cuentan en el termómetro, con su bloque."""
    unplaced = storage.unplaced_sources(conn)
    result: dict[str, str] = {}
    for source in storage.list_sources(conn):
        if not source.enabled or source.category != "general":
            continue
        if source.ideology not in _BLOCK_OF or source.id in unplaced:
            continue
        result[source.id] = _BLOCK_OF[source.ideology]
    return result


def _block_totals(counted: Mapping[str, str]) -> Counter:
    return Counter(counted.values())


def thermometer_available(conn) -> bool:
    """¿Hay al menos 4 medios a cada lado? Sin montar el feed."""
    totals = _block_totals(_counted_sources(conn))
    return (
        totals["izquierda"] >= _MIN_BLOCK_SOURCES
        and totals["derecha"] >= _MIN_BLOCK_SOURCES
    )


def thermometer(
    conn,
    settings: Settings,
    now: datetime,
    source_orders: Mapping[str, Sequence[str]] | None = None,
) -> dict:
    """Asuntos que la izquierda y la derecha tratan de forma desigual.

    Compara todos los medios, sin las exclusiones de cada cuenta: quitar
    medios de un solo lado inventaría diferencias.
    """
    counted = _counted_sources(conn)
    totals = _block_totals(counted)
    if (
        totals["izquierda"] < _MIN_BLOCK_SOURCES
        or totals["derecha"] < _MIN_BLOCK_SOURCES
    ):
        return {"disponible": False, "izquierda": [], "derecha": []}

    feed = ranker.build_feed(
        conn,
        settings,
        "general",
        now,
        _THERMOMETER_LIMIT,
        0,
        source_orders=source_orders,
    )
    left: list[tuple[float, models.RankedStory, dict]] = []
    right: list[tuple[float, models.RankedStory, dict]] = []
    for item in feed:
        bundle = item.bundle
        if ranker._is_sports(bundle):
            continue
        carried = {
            appearance.source_id
            for appearance in bundle.appearances
            if appearance.position is not None
            and appearance.source_id in counted
        }
        if len(carried) < _MIN_STORY_SOURCES:
            continue
        shares = Counter(counted[source_id] for source_id in carried)
        blocks = {
            block: {
                "llevan": shares[block],
                "total": totals[block],
            }
            for block, _ideologies in _BLOCKS
        }
        difference = (
            shares["izquierda"] / totals["izquierda"]
            - shares["derecha"] / totals["derecha"]
        )
        if difference >= _MIN_DIFFERENCE:
            left.append((difference, item, blocks))
        elif difference <= -_MIN_DIFFERENCE:
            right.append((difference, item, blocks))

    left.sort(key=lambda entry: entry[0], reverse=True)
    right.sort(key=lambda entry: entry[0])
    left = left[:_MAX_THERMOMETER]
    right = right[:_MAX_THERMOMETER]
    stories = serialize_items(
        conn, settings, [entry[1] for entry in left + right]
    )
    left_count = len(left)
    return {
        "disponible": True,
        "izquierda": [
            {"story": stories[index], "bloques": entry[2]}
            for index, entry in enumerate(left)
        ],
        "derecha": [
            {"story": stories[left_count + index], "bloques": entry[2]}
            for index, entry in enumerate(right)
        ],
    }


def serialize_items(
    conn,
    settings: Settings,
    items: Sequence[models.RankedStory],
) -> list[dict]:
    """Historias con el mismo formato que la Portada."""
    if not items:
        return []
    prepared = serialize.feed_items(items)
    generic = serialize.generic_images(conn, settings)
    titles = storage.title_versions(
        conn,
        [
            article.id
            for item in prepared
            for article in item.bundle.articles
        ],
    )
    ideologies = {
        source.id: source.ideology
        for source in storage.list_sources(conn, include_removed=True)
    }
    redactions = storage.story_redactions(
        conn, [item.bundle.id for item in prepared]
    )
    photo_entries = photo_priority.get_entries(conn)
    allowed = photo_match.allowed_images(
        conn, [item.bundle for item in prepared], redactions
    )
    return [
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
        for item in prepared
    ]
