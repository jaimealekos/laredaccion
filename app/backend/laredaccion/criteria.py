"""«Tu criterio»: parejas para votar y peso sugerido de la trascendencia.

Compara historias de la Portada por pares informativos (las que cambiarían de
orden según el peso) y ajusta por máxima verosimilitud logística el peso que
explicaría las elecciones guardadas.
"""

import math
import zlib
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

from . import models, ranker, storage, summaries
from .config import Settings

DEFAULT_WEIGHT = ranker.DEFAULT_RELEVANCE_WEIGHT
NEEDED = 30

_PAIR_POOL = 100
_MIN_WEIGHT = 0.03
_MAX_WEIGHT = 0.45
_MAX_USES = 2
# Pesos probados al sugerir: de 0 a 0,5, cada 0,01.
_GRID_WEIGHTS = tuple(step / 100 for step in range(51))
_GRID_KS = (0.5, 1.0, 2.0, 4.0, 8.0)
_PRIOR_VOTES = 20.0
_CHOICES = ("a", "b", "igual")


class Pair(NamedTuple):
    """Dos historias orientadas como «a» y «b» sin pista de nota."""

    a: models.StoryBundle
    b: models.StoryBundle


def pairs(conn, settings: Settings, now: datetime, limit: int = 20) -> list[Pair]:
    """Parejas informativas repartidas por su peso de empate."""
    if limit <= 0:
        return []
    ranked = ranker.build_feed(
        conn, settings, "general", now, _PAIR_POOL, 0
    )
    unplaced = storage.unplaced_sources(conn)
    stories: list[tuple[models.StoryBundle, float, float]] = []
    for item in ranked:
        bundle = item.bundle
        if bundle.relevance is None or ranker._is_sports(bundle):
            continue
        attention, relevance = ranker.components(
            bundle, settings, now, unplaced
        )
        stories.append((bundle, attention, relevance))

    voted = _voted_pairs(conn)
    candidates = []
    for first_index, first in enumerate(stories):
        for second in stories[first_index + 1 :]:
            bundle_a, attention_a, relevance_a = first
            bundle_b, attention_b, relevance_b = second
            difference = relevance_b - relevance_a
            if difference == 0:
                continue
            weight = (attention_a - attention_b) / difference
            if not _MIN_WEIGHT <= weight <= _MAX_WEIGHT:
                continue
            low_id, high_id = sorted((bundle_a.id, bundle_b.id))
            if (low_id, high_id) in voted:
                continue
            low_bundle, high_bundle = (
                (bundle_a, bundle_b)
                if bundle_a.id == low_id
                else (bundle_b, bundle_a)
            )
            if zlib.crc32(f"{low_id}-{high_id}".encode("utf-8")) % 2 == 0:
                oriented = Pair(low_bundle, high_bundle)
            else:
                oriented = Pair(high_bundle, low_bundle)
            candidates.append((weight, low_id, high_id, oriented))

    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    width = (_MAX_WEIGHT - _MIN_WEIGHT) / limit
    bins: list[list[tuple]] = [[] for _ in range(limit)]
    for candidate in candidates:
        index = int((candidate[0] - _MIN_WEIGHT) / width)
        index = max(0, min(limit - 1, index))
        bins[index].append(candidate)

    chosen: list[tuple] = []
    uses: Counter[int] = Counter()
    taken: set[tuple[int, int]] = set()

    def usable(candidate) -> bool:
        _weight, low_id, high_id, _pair = candidate
        return (
            (low_id, high_id) not in taken
            and uses[low_id] < _MAX_USES
            and uses[high_id] < _MAX_USES
        )

    def take(candidate) -> None:
        _weight, low_id, high_id, _pair = candidate
        chosen.append(candidate)
        taken.add((low_id, high_id))
        uses[low_id] += 1
        uses[high_id] += 1

    for bucket in bins:
        for candidate in bucket:
            if usable(candidate):
                take(candidate)
                break
    if len(chosen) < limit:
        for candidate in candidates:
            if len(chosen) >= limit:
                break
            if usable(candidate):
                take(candidate)
    return [candidate[3] for candidate in chosen]


def _voted_pairs(conn) -> set[tuple[int, int]]:
    rows = conn.execute(
        "SELECT story_a, story_b FROM criteria_votes"
    ).fetchall()
    return {
        tuple(sorted((int(row["story_a"]), int(row["story_b"]))))
        for row in rows
    }


def display_text(bundle, redaction) -> tuple[str, str | None]:
    """Titular y entradilla a ciegas, sin nota ni número de medios."""
    if (
        redaction is not None
        and redaction.state == "lista"
        and redaction.headline
        and redaction.standfirst
        and redaction.paragraphs
    ):
        return redaction.headline, redaction.standfirst
    title = bundle.generated_title or bundle.title
    return title, summaries.best_summary(bundle.articles)


def list_votes(conn) -> list:
    """Todos los votos guardados, del más antiguo al más reciente."""
    return conn.execute(
        "SELECT * FROM criteria_votes ORDER BY id"
    ).fetchall()


def vote_counts(votes: Sequence) -> tuple[int, int]:
    """Total de votos y cuántos son decisivos (no «igual»)."""
    total = len(votes)
    decisive = sum(1 for vote in votes if vote["choice"] != "igual")
    return total, decisive


def record_vote(
    conn,
    settings: Settings,
    now: datetime,
    story_a: int,
    story_b: int,
    choice: str,
) -> None:
    """Calcula y guarda un voto con las medidas de ese momento.

    Se rechaza si una de las dos ya no tiene nota: tras una fusión, el valor
    por defecto falsearía el peso sugerido.
    """
    if choice not in _CHOICES:
        raise ValueError("La elección debe ser a, b o igual")
    if story_a == story_b:
        raise ValueError("Las dos historias no pueden ser la misma")
    bundle_a = _votable(conn, story_a)
    bundle_b = _votable(conn, story_b)
    if bundle_a.id == bundle_b.id:
        raise ValueError("Las dos historias se han unido en una")
    unplaced = storage.unplaced_sources(conn)
    attention_a, relevance_a = ranker.components(
        bundle_a, settings, now, unplaced
    )
    attention_b, relevance_b = ranker.components(
        bundle_b, settings, now, unplaced
    )
    redactions = storage.story_redactions(conn, [story_a, story_b])
    title_a, _standfirst_a = display_text(
        bundle_a, redactions.get(story_a)
    )
    title_b, _standfirst_b = display_text(
        bundle_b, redactions.get(story_b)
    )
    with conn:
        conn.execute(
            """
            INSERT INTO criteria_votes (
              at, story_a, story_b, title_a, title_b,
              attention_a, attention_b, relevance_a, relevance_b, choice
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now.isoformat(),
                story_a,
                story_b,
                title_a,
                title_b,
                attention_a,
                attention_b,
                relevance_a,
                relevance_b,
                choice,
            ),
        )


def _votable(conn, story_id: int) -> models.StoryBundle:
    """La historia tal como la puntúa la Portada, con nota real."""
    bundle = ranker.feed_version(storage.story_detail(conn, story_id))
    if bundle is None or bundle.relevance is None:
        raise ValueError(
            "Una de las noticias ha cambiado y ya no se puede comparar"
        )
    return bundle


def save_weight(conn, weight: float | None, now: datetime) -> None:
    """Guarda el peso o vuelve al de por defecto con `None`."""
    if weight is None:
        with conn:
            conn.execute("DELETE FROM criteria_weight WHERE id = 1")
        return
    weight = float(weight)
    if not math.isfinite(weight) or not 0.0 <= weight <= 0.5:
        raise ValueError("El peso debe estar entre 0 y 0,5")
    with conn:
        conn.execute(
            """
            INSERT INTO criteria_weight (id, weight, at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              weight = excluded.weight, at = excluded.at
            """,
            (weight, now.isoformat()),
        )


def suggest(
    votes: Sequence, current_weight: float = DEFAULT_WEIGHT
) -> dict | None:
    """Peso que explican los votos, acercado al de por defecto."""
    records = []
    for vote in votes:
        choice = vote["choice"]
        if choice == "igual":
            continue
        records.append(
            (
                choice == "a",
                float(vote["attention_a"]) - float(vote["attention_b"]),
                float(vote["relevance_a"]) - float(vote["relevance_b"]),
            )
        )
    count = len(records)
    if count < NEEDED:
        return None

    best_likelihood: float | None = None
    best_weight = 0.0
    for weight in _GRID_WEIGHTS:
        for strength in _GRID_KS:
            likelihood = 0.0
            for choice_a, attention_delta, relevance_delta in records:
                value = strength * (
                    attention_delta + weight * relevance_delta
                )
                likelihood += _log_sigmoid(
                    value if choice_a else -value
                )
            if best_likelihood is None or likelihood > best_likelihood:
                best_likelihood = likelihood
                best_weight = weight
    adjusted = (
        count * best_weight + _PRIOR_VOTES * DEFAULT_WEIGHT
    ) / (count + _PRIOR_VOTES)
    weight = round(adjusted, 2)
    return {
        "weight": weight,
        "agreement_now": _agreement(records, current_weight),
        "agreement_suggested": _agreement(records, weight),
    }


def _log_sigmoid(value: float) -> float:
    if value >= 0:
        return -math.log1p(math.exp(-value))
    return value - math.log1p(math.exp(value))


def _agreement(records: Sequence[tuple[bool, float, float]], weight: float) -> float:
    correct = 0
    for choice_a, attention_delta, relevance_delta in records:
        difference = attention_delta + weight * relevance_delta
        if (choice_a and difference > 0) or (
            not choice_a and difference < 0
        ):
            correct += 1
    return correct / len(records)
