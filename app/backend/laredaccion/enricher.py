"""Etiquetado en lote de artículos pendientes con la IA.

Construye el prompt, interpreta la respuesta y guarda tema, subtema,
entidades, tipo, ámbito y embedding. Si la IA falla, el lote se marca como
fallido y se pospone al siguiente ciclo.
"""

import logging
from collections.abc import Sequence

import numpy as np

from . import models, storage
from .ai_client import AIClient, AIError

_MAX_BATCHES = 20
_SUMMARY_PROMPT_CHARS = 200
_SUMMARY_EMBED_CHARS = 300
_MAX_ENTITIES = 6

_SCHEMA = (
    '{"items":[{"i":<int>,"topic":<uno de TOPICS>,'
    '"subtopic":<texto corto o null>,'
    f'"entities":[<hasta {_MAX_ENTITIES} nombres propios normalizados: '
    'personas, organizaciones, lugares, países>],'
    '"kind":<uno de KINDS>,"scope":<uno de SCOPES>}]}'
)

_LOGGER = logging.getLogger(__name__)


def build_tag_prompt(articles: Sequence[models.Article]) -> tuple[str, str]:
    """Devuelve el mensaje de sistema y el de usuario para etiquetar."""
    system = (
        "Eres un clasificador de titulares de prensa española; "
        "responde solo JSON."
    )
    lines = [
        "Clasifica los titulares y devuelve exactamente este JSON:",
        _SCHEMA,
        "",
        "TOPICS: " + ", ".join(models.TOPICS),
        "KINDS: " + ", ".join(models.KINDS),
        "SCOPES: " + ", ".join(models.SCOPES),
        "",
        "Titulares:",
    ]
    for index, article in enumerate(articles):
        line = f"{index}. [{article.source_id}] {article.title}"
        if article.summary:
            line += f" — {article.summary[:_SUMMARY_PROMPT_CHARS]}"
        lines.append(line)
    return system, "\n".join(lines)


def parse_tag_response(
    data: dict, articles: Sequence[models.Article]
) -> dict[int, dict]:
    """Convierte la respuesta de la IA en etiquetas por id de artículo."""
    if not isinstance(data, dict):
        return {}
    items = data.get("items")
    if not isinstance(items, list):
        return {}

    result: dict[int, dict] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        index = item.get("i")
        if not isinstance(index, int) or isinstance(index, bool):
            continue
        if index < 0 or index >= len(articles):
            continue

        article = articles[index]
        if article.id in result:
            continue

        topic = item.get("topic")
        if topic not in models.TOPICS:
            topic = "otros"
        kind = item.get("kind")
        if kind not in models.KINDS:
            kind = "otros"
        scope = item.get("scope")
        if scope not in models.SCOPES:
            scope = "espana"

        subtopic = item.get("subtopic")
        if not isinstance(subtopic, str) or not subtopic.strip():
            subtopic = None
        else:
            subtopic = subtopic.strip()

        result[article.id] = {
            "topic": topic,
            "subtopic": subtopic,
            "entities": _clean_entities(item.get("entities")),
            "kind": kind,
            "scope": scope,
        }
    return result


def embedding_text(article: models.Article) -> str:
    """Texto que se vectoriza: instrucción, título y, si hay, el resumen recortado."""
    text = article.title
    if article.summary:
        text += ". " + article.summary[:_SUMMARY_EMBED_CHARS]
    return models.ARTICLE_EMBED_INSTRUCTION + text


def enrich_pending(
    conn,
    ai: AIClient,
    batch_size: int,
    max_attempts: int,
) -> models.EnrichStats:
    """Etiqueta por lotes todos los pendientes que permite una pasada."""
    tagged_total = 0
    failed_total = 0

    for _ in range(_MAX_BATCHES):
        batch = storage.pending_enrichment(conn, batch_size, max_attempts)
        if not batch:
            break

        system, user = build_tag_prompt(batch)
        try:
            data = ai.chat_json("tag", system, user)
            parsed = parse_tag_response(data, batch)
            tagged_articles = [
                article for article in batch if article.id in parsed
            ]
            vectors = ai.embed(
                "embed",
                [embedding_text(article) for article in tagged_articles],
            )
        except AIError as exc:
            _LOGGER.warning(
                "Etiquetado interrumpido: la IA falló (%s); "
                "se reintentará en el próximo ciclo",
                exc,
            )
            storage.mark_enrichment_failed(conn, [a.id for a in batch])
            failed_total += len(batch)
            break

        enrichments = [
            _enrichment(article, parsed[article.id], vector)
            for article, vector in zip(tagged_articles, vectors)
        ]
        storage.save_enrichment(conn, enrichments)
        missing = [
            article.id for article in batch if article.id not in parsed
        ]
        storage.mark_enrichment_failed(conn, missing)

        tagged_total += len(enrichments)
        failed_total += len(missing)

    return models.EnrichStats(tagged=tagged_total, failed=failed_total)


def _enrichment(
    article: models.Article, info: dict, vector: np.ndarray
) -> models.Enrichment:
    return models.Enrichment(
        article_id=article.id,
        topic=info["topic"],
        subtopic=info["subtopic"],
        entities=info["entities"],
        kind=info["kind"],
        scope=info["scope"],
        embedding=vector,
    )


def _clean_entities(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    result: list[str] = []
    seen: set[str] = set()
    for entity in value:
        if not isinstance(entity, str):
            continue
        text = entity.strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
        if len(result) == _MAX_ENTITIES:
            break
    return tuple(result)
