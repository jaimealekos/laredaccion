"""Fotos del mismo hecho que el titular que muestra la historia.

Compara la foto de cada artículo con el vector del titular mostrado
(redactado si lo hay) y descarta las de otros asuntos.
"""

import logging
from collections.abc import Mapping, Sequence

import numpy as np

from . import models, storage
from .ai_client import AIClient, AIError

_LOGGER = logging.getLogger(__name__)

_SAME_FACT = 0.60
_CLOSEST_FLOOR = 0.45
_EMBED_MAX = 200


def embed_headlines(conn, ai: AIClient) -> int:
    """Calcula y guarda los vectores de titulares redactados pendientes."""
    pending = storage.redactions_without_vector(conn, _EMBED_MAX)
    if not pending:
        return 0
    texts = [
        models.ARTICLE_EMBED_INSTRUCTION
        + headline
        + ". "
        + (standfirst or "")
        for _story_id, headline, standfirst in pending
    ]
    try:
        vectors = ai.embed("embed", texts)
    except AIError as exc:
        _LOGGER.warning(
            "Fotos: no se pudieron calcular los vectores de titulares "
            "redactados (%s)",
            exc,
        )
        return 0
    for (story_id, headline, _standfirst), vector in zip(pending, vectors):
        storage.save_headline_vector(
            conn,
            story_id,
            headline,
            np.asarray(vector, dtype=np.float32),
        )
    return len(pending)


def allowed_images(
    conn,
    bundles: Sequence[models.StoryBundle],
    redactions: Mapping[int, models.StoryRedaction] | None,
) -> dict[int, frozenset[str]]:
    """Direcciones de imagen admitidas por historia, o ausente si no filtra."""
    story_ids = [bundle.id for bundle in bundles]
    headline_vectors = storage.headline_vectors(conn, story_ids)
    references: dict[int, np.ndarray | None] = {}
    lead_ids: dict[int, int | None] = {}
    candidates: dict[int, list[models.Article]] = {}
    needed_ids: set[int] = set()

    for bundle in bundles:
        redaction = (redactions or {}).get(bundle.id)
        raw_reference = (
            headline_vectors.get(bundle.id)
            if redaction is not None and redaction.state == "lista"
            else None
        )
        reference = (
            _normalize(raw_reference) if raw_reference is not None else None
        )
        source_articles = _source_articles(bundle)
        articles = [item for item in source_articles if item.image]
        candidates[bundle.id] = articles
        needed_ids.update(item.id for item in articles)
        lead = bundle.articles[0] if bundle.articles else None
        if reference is not None:
            references[bundle.id] = reference
            lead_ids[bundle.id] = None
            continue
        if lead is None:
            references[bundle.id] = None
            lead_ids[bundle.id] = None
            continue
        needed_ids.add(lead.id)
        references[bundle.id] = None
        lead_ids[bundle.id] = lead.id

    article_vectors = storage.article_vectors(conn, sorted(needed_ids))
    result: dict[int, frozenset[str]] = {}
    for bundle in bundles:
        reference = references[bundle.id]
        lead_id = lead_ids.get(bundle.id)
        lead = bundle.articles[0] if bundle.articles else None
        if reference is None:
            vector = (
                article_vectors.get(lead_id)
                if lead_id is not None
                else None
            )
            if vector is None:
                continue
            reference = _normalize(vector)
            if reference is None:
                continue

        allowed: set[str] = set()
        if lead_id is not None and lead is not None and lead.image:
            allowed.add(lead.image)

        valid: list[tuple[str, np.ndarray]] = []
        for item in candidates[bundle.id]:
            vector = article_vectors.get(item.id)
            if vector is None:
                continue
            normalized = _normalize(vector)
            if normalized is None:
                continue
            valid.append((item.image, normalized))

        if valid:
            matrix = np.stack([vector for _image, vector in valid])
            similarities = matrix @ reference
            same = {
                image
                for (image, _vector), score in zip(valid, similarities)
                if float(score) >= _SAME_FACT
            }
            if same:
                allowed.update(same)
            else:
                closest = int(np.argmax(similarities))
                if float(similarities[closest]) >= _CLOSEST_FLOOR:
                    allowed.add(valid[closest][0])

        result[bundle.id] = frozenset(allowed)
    return result


def _source_articles(
    bundle: models.StoryBundle,
) -> Sequence[models.Article]:
    if bundle.full_articles is not None:
        return bundle.full_articles
    return bundle.articles


def _normalize(vector) -> np.ndarray | None:
    """Vector unitario; `None` si no tiene dirección (nulo)."""
    array = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(array.astype(np.float64)))
    if norm == 0.0 or not np.isfinite(norm):
        return None
    return (array / norm).astype(np.float32)
