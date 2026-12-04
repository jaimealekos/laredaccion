"""Perfil de interés a partir de los eventos de lectura.

Convierte impresiones, aperturas, vueltas y expansiones en un valor por
artículo, lo mezcla con el texto de perfil y puntúa artículos con una
explicación legible.
"""

import hashlib
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta

import numpy as np

from . import models, storage, userdata
from .ai_client import AIClient, AIError
from .config import InterestParams

_LOGGER = logging.getLogger(__name__)

_SECONDS_PER_DAY = 86_400
_BOUNCE_MS = 10_000
_RETURN_UNIT_MS = 60_000
_RETURN_MAX_UNITS = 5.0
_RETURN_GAIN = 0.4
_BOUNCE_VALUE = 0.2
_IGNORED_IMPRESSION_MS = 2_000
_IGNORED_VALUE = -0.15
_EXPAND_GAIN = 0.3
_MIN_SIGNAL = -1.0
_MAX_SIGNAL = 3.0
_MIN_STORED_WEIGHT = 0.02
_WEIGHT_FEATURES = 4
_EXPLAIN_FEATURES = 3
_MIN_VECTOR_EXPLANATION = 0.05


def signal_value(events: Sequence[models.Event]) -> float:
    """Valor de señal de un artículo a partir de sus eventos."""
    value = 0.0
    if any(event.type == "open" for event in events):
        value = 1.0
        returns = [event.ms for event in events if event.type == "return"]
        if returns:
            longest = max(returns)
            if longest < _BOUNCE_MS:
                value = _BOUNCE_VALUE
            else:
                units = min(longest / _RETURN_UNIT_MS, _RETURN_MAX_UNITS)
                value += units * _RETURN_GAIN
    elif any(
        event.type == "impression" and event.ms >= _IGNORED_IMPRESSION_MS
        for event in events
    ):
        value = _IGNORED_VALUE

    if any(event.type == "expand" for event in events):
        value += _EXPAND_GAIN

    return float(min(max(value, _MIN_SIGNAL), _MAX_SIGNAL))


def article_features(article: models.Article) -> list[str]:
    """Rasgos del artículo que se usan como claves del perfil."""
    features: list[str] = []
    if article.topic is not None:
        features.append(f"topic:{article.topic}")
    if article.kind is not None:
        features.append(f"kind:{article.kind}")
    if article.scope is not None:
        features.append(f"scope:{article.scope}")
    features.append(f"source:{article.source_id}")
    for entity in article.entities:
        features.append(f"entity:{entity.lower()}")
    return features


def build_profile(
    samples: Sequence[tuple[models.Article, float, datetime]],
    text_vector: np.ndarray | None,
    text_hash: str,
    params: InterestParams,
    now: datetime,
) -> models.InterestProfile:
    """Calcula pesos por rasgo y vector de perfil a partir de las muestras."""
    totals: dict[str, float] = {}
    decay_total = 0.0
    vector_sum: np.ndarray | None = None

    for article, value, last_event in samples:
        age_days = (now - last_event).total_seconds() / _SECONDS_PER_DAY
        decay = 0.5 ** (age_days / params.half_life_days)
        decay_total += decay

        for feature in article_features(article):
            totals[feature] = totals.get(feature, 0.0) + value * decay

        if article.embedding is not None:
            contribution = (
                value * decay * np.asarray(article.embedding, dtype=np.float32)
            )
            vector_sum = (
                contribution if vector_sum is None else vector_sum + contribution
            )

    weights: dict[str, float] = {}
    for feature, total in totals.items():
        weight = float(np.tanh(total / (decay_total + params.prior)))
        if abs(weight) >= _MIN_STORED_WEIGHT:
            weights[feature] = weight

    if text_vector is not None:
        text_part = params.text_weight * np.asarray(text_vector, dtype=np.float32)
        vector_sum = text_part if vector_sum is None else vector_sum + text_part

    vector = None
    if vector_sum is not None:
        norm = float(np.linalg.norm(vector_sum))
        if norm > 0:
            vector = (vector_sum / norm).astype(np.float32)

    return models.InterestProfile(
        weights=weights,
        vector=vector,
        text_hash=text_hash,
        text_vector=(
            np.asarray(text_vector, dtype=np.float32)
            if text_vector is not None
            else None
        ),
        updated_at=now,
    )


def interest_score(
    article: models.Article,
    profile: models.InterestProfile,
    params: InterestParams,
) -> tuple[float, list[tuple[str, float]]]:
    """Nota del artículo con su explicación, ambas en el rango acordado."""
    cosine_part = _vector_match(article.embedding, profile.vector, params)

    scored = [
        (feature, profile.weights[feature])
        for feature in article_features(article)
        if feature in profile.weights
    ]
    scored.sort(key=lambda item: abs(item[1]), reverse=True)

    top = scored[:_WEIGHT_FEATURES]
    weights_part = (
        sum(weight for _, weight in top) / len(top) if top else 0.0
    )

    score = params.vector_share * cosine_part + (
        1 - params.vector_share
    ) * weights_part
    score = float(min(max(score, -1.0), 1.0))

    explanation = _explanation(scored[:_EXPLAIN_FEATURES], params)
    vector_part = params.vector_share * cosine_part
    if abs(vector_part) >= _MIN_VECTOR_EXPLANATION:
        explanation.append(("parecido a lo que lees", vector_part))
        explanation.sort(key=lambda item: abs(item[1]), reverse=True)

    return score, explanation


def update_profile(
    conn,
    ai: AIClient,
    profile_text: str,
    params: InterestParams,
    now: datetime,
    user_id: int | None = None,
) -> models.InterestProfile:
    """Recalcula y guarda el perfil de una cuenta con sus eventos de la ventana."""
    if user_id is None:
        raise ValueError("update_profile necesita el usuario")
    since = now - timedelta(days=params.window_days)
    grouped: dict[int, list[models.Event]] = {}
    for event in userdata.events_since(conn, user_id, since):
        grouped.setdefault(event.article_id, []).append(event)

    samples: list[tuple[models.Article, float, datetime]] = []
    articles = storage.articles_by_ids(conn, list(grouped))
    for article in articles:
        article_events = grouped[article.id]
        value = signal_value(article_events)
        if value == 0:
            continue
        last_event = max(event.ts for event in article_events)
        samples.append((article, value, last_event))

    saved = userdata.load_profile(conn, user_id)
    new_hash = (
        hashlib.sha256(profile_text.encode("utf-8")).hexdigest()
        if profile_text
        else ""
    )
    text_vector, text_hash = _text_vector(ai, profile_text, new_hash, saved)

    profile = build_profile(samples, text_vector, text_hash, params, now)
    userdata.save_profile(conn, user_id, profile)
    return profile


def _text_vector(
    ai: AIClient,
    profile_text: str,
    text_hash: str,
    saved: models.InterestProfile | None,
) -> tuple[np.ndarray | None, str]:
    """Vector del texto y hash que debe guardarse junto a él.

    Si el texto no cambió se reutiliza el vector guardado. Si la IA falla se
    conserva el hash anterior para volver a intentarlo en el próximo ciclo.
    """
    if not profile_text:
        return None, ""
    if saved is not None and saved.text_hash == text_hash:
        return saved.text_vector, text_hash
    try:
        return ai.embed("profile", [models.QUERY_EMBED_INSTRUCTION + profile_text])[0], text_hash
    except AIError as exc:
        _LOGGER.warning(
            "No se pudo vectorizar el perfil (%s); se reutiliza el guardado",
            exc,
        )
        if saved is None:
            return None, ""
        return saved.text_vector, saved.text_hash


def _vector_match(
    article_vector: np.ndarray | None,
    profile_vector: np.ndarray | None,
    params: InterestParams,
) -> float:
    if article_vector is None or profile_vector is None:
        return 0.0
    a = np.asarray(article_vector, dtype=np.float32)
    p = np.asarray(profile_vector, dtype=np.float32)
    norm = float(np.linalg.norm(a) * np.linalg.norm(p))
    if norm == 0:
        return 0.0
    cosine = float(np.dot(a, p) / norm)
    return float(
        np.clip(
            (cosine - params.cos_center) / params.cos_scale, -1.0, 1.0
        )
    )


def _explanation(
    scored: Sequence[tuple[str, float]], params: InterestParams
) -> list[tuple[str, float]]:
    factor = (1 - params.vector_share) / _WEIGHT_FEATURES
    return [
        (_feature_label(feature), factor * weight)
        for feature, weight in scored
    ]


def _feature_label(feature: str) -> str:
    prefix, _, value = feature.partition(":")
    if prefix == "topic":
        return "tema: " + models.TOPIC_LABELS.get(value, value).lower()
    if prefix == "kind":
        return "tipo: " + models.KIND_LABELS.get(value, value).lower()
    if prefix == "scope":
        return "ámbito: " + models.SCOPE_LABELS.get(value, value).lower()
    if prefix == "source":
        return "medio: " + value
    return "sobre: " + value
