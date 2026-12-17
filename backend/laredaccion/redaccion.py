"""Redacción propia de las historias de portada con las pautas de Auténtico Estilete.

Toma las historias del top 40 de la Portada general, extrae el texto completo
de hasta cinco fuentes distintas (bajo demanda y con caché), construye un
dosier etiquetado [A], [B]…, pide una única redacción a la IA (titular,
entradilla y cuerpo), valida fidelidad por código y guarda el resultado.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import models, ranker, storage
from .ai_client import AIClient, AIError
from .config import Settings
from .estilete import fidelity, verificacion
from .estilete.extractor import NotAnArticle, extract_html

_LOGGER = logging.getLogger(__name__)

FetchHtml = Callable[[models.Article], tuple[str | None, str | None]]
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_MAX_HEADLINE_WORDS = 15
_SCHEMA = (
    '{"headline": "<titular>", "standfirst": "<entradilla>", '
    '"paragraphs": ["<párrafo 1>", "..."]}'
)
_BAD_QUOTE_CHARS = "“”\""


class RedaccionError(ValueError):
    """La respuesta de la IA no cumple el contrato de redacción."""


@dataclass(frozen=True)
class SourceDoc:
    """Una fuente ya extraída que entra en el dosier de redacción."""

    article_id: int
    source_id: str
    source_name: str
    headline: str
    standfirst: str | None
    blocks: tuple[models.TextBlock, ...]
    text_hash: str
    date: str | None


@lru_cache(maxsize=1)
def _prompts() -> tuple[str, str, str]:
    base = Path(__file__).resolve().parent / "estilete" / "prompts"
    rewrite = (base / "reescritura.md").read_text(encoding="utf-8").strip()
    fusion = (base / "fusion-fuentes.md").read_text(encoding="utf-8").strip()
    system = f"{rewrite}\n\n{fusion}"
    fingerprint = hashlib.sha256(
        (system + "\n\n" + _SCHEMA).encode("utf-8")
    ).hexdigest()[:16]
    return system, fingerprint, _SCHEMA


def prompt_fingerprint() -> str:
    """Huella de las instrucciones y el esquema de salida."""
    return _prompts()[1]


def _model_name(ai) -> str:
    model = getattr(ai, "chat_model", None)
    return str(model) if model else "desconocido"


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    return text[:limit].rstrip()


def _block_line(block: models.TextBlock) -> str:
    if block.kind == "ladillo":
        return f"## {block.text}"
    if block.kind == "item":
        return f"- {block.text}"
    return block.text


def dossier_text(
    docs: Sequence[SourceDoc],
    max_chars_fuente: int,
    max_chars_total: int,
) -> str:
    """Texto multi-fuente etiquetado [A], [B]… con bloques numerados."""
    parts: list[str] = []
    remaining = max_chars_total
    for index, doc in enumerate(docs):
        if remaining <= 0:
            break
        letter = _LETTERS[index % len(_LETTERS)]
        lines = [
            f"[{letter}] MEDIO: {doc.source_name}",
            f"FECHA: {doc.date or '(sin fecha)'}",
            f"TITULAR: {doc.headline}",
            f"ENTRADILLA: {doc.standfirst or '(sin entradilla)'}",
        ]
        lines.extend(
            f"[{letter}{number}] {_block_line(block)}"
            for number, block in enumerate(doc.blocks, start=1)
        )
        limit = min(max_chars_fuente, remaining)
        text = _truncate("\n".join(lines), limit)
        parts.append(text)
        remaining -= len(text)
    return "\n=====\n".join(parts)


def build_prompt(docs: Sequence[SourceDoc], settings: Settings) -> tuple[str, str]:
    """Mensajes de sistema y usuario para redactar una historia."""
    system, _fingerprint, _schema = _prompts()
    user = dossier_text(
        docs,
        settings.redaccion.max_chars_fuente,
        settings.redaccion.max_chars_total,
    )
    return f"{system}\n\nDevuelve SOLO JSON con este esquema: {_schema}.", user


def source_text(docs: Sequence[SourceDoc]) -> str:
    """Todo el texto de las fuentes, para la comprobación de fidelidad."""
    parts = []
    for doc in docs:
        # El nombre del medio y la fecha del dosier también son datos de la
        # fuente: permiten atribuir «según 20minutos» sin falsos positivos.
        parts.extend([doc.source_name, doc.date or "", doc.headline, doc.standfirst or ""])
        parts.extend(block.text for block in doc.blocks)
    return "\n".join(part for part in parts if part)


def parse_redaction(data: object) -> tuple[str, str, tuple[str, ...]]:
    """Valida y normaliza la respuesta JSON de la IA."""
    if not isinstance(data, dict):
        raise RedaccionError("La IA no devolvió un objeto JSON")
    headline = data.get("headline")
    standfirst = data.get("standfirst")
    paragraphs = data.get("paragraphs")
    if not isinstance(headline, str) or not headline.strip():
        raise RedaccionError("Falta el titular de la redacción")
    if not isinstance(standfirst, str) or not standfirst.strip():
        raise RedaccionError("Falta la entradilla de la redacción")
    if not isinstance(paragraphs, list) or not paragraphs:
        raise RedaccionError("Falta el cuerpo de la redacción")
    clean_paragraphs: list[str] = []
    for paragraph in paragraphs:
        if not isinstance(paragraph, str) or not paragraph.strip():
            raise RedaccionError("El cuerpo contiene un párrafo vacío o inválido")
        clean_paragraphs.append(" ".join(paragraph.split()))
    clean_headline = " ".join(headline.split())
    clean_standfirst = " ".join(standfirst.split())
    if len(clean_headline.split()) > _MAX_HEADLINE_WORDS:
        raise RedaccionError(
            f"El titular tiene más de {_MAX_HEADLINE_WORDS} palabras"
        )
    if "?" in clean_headline or "¿" in clean_headline:
        raise RedaccionError("El titular no puede ser una pregunta")
    if any(char in clean_headline for char in _BAD_QUOTE_CHARS):
        raise RedaccionError("El titular no puede llevar comillas")
    if not re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", clean_headline):
        raise RedaccionError("El titular no tiene texto válido")
    return clean_headline, clean_standfirst, tuple(clean_paragraphs)


def _input_hash(prompt_hash: str, model: str, docs: Sequence[SourceDoc]) -> str:
    payload = {
        "prompt_hash": prompt_hash,
        "model": model,
        "sources": [[doc.article_id, doc.text_hash] for doc in docs],
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]


def _doc_from_text(
    article: models.Article,
    source_name: str,
    text: models.ArticleText,
) -> SourceDoc:
    return SourceDoc(
        article_id=article.id,
        source_id=article.source_id,
        source_name=source_name,
        headline=text.headline or article.title,
        standfirst=text.standfirst or article.summary,
        blocks=text.blocks,
        text_hash=text.text_hash,
        date=(
            article.published_at.isoformat()
            if article.published_at is not None
            else article.first_seen.isoformat()
        ),
    )


def _candidates_for_story(
    conn, bundle: models.StoryBundle, max_fuentes: int
) -> tuple[list[models.Article], dict[int, models.ArticleText]]:
    """Un artículo por medio distinto (el más completo), en orden canónico."""
    texts = storage.article_texts(conn, [article.id for article in bundle.articles])
    groups: dict[str, list[models.Article]] = {}
    order: list[str] = []
    for article in bundle.articles:
        if article.source_id not in groups:
            groups[article.source_id] = []
            order.append(article.source_id)
        groups[article.source_id].append(article)

    def _rank(article: models.Article) -> tuple[int, int, int]:
        text = texts.get(article.id)
        if text is not None and not text.error and text.blocks and text.text_hash:
            return (2, sum(len(block.text) for block in text.blocks), 0)
        return (1, len(article.summary or ""), len(article.title))

    candidates: list[models.Article] = []
    for source_id in order:
        candidates.append(max(groups[source_id], key=_rank))
    return candidates, texts


def _cached_docs(
    candidates: Sequence[models.Article],
    texts: dict[int, models.ArticleText],
    bundle: models.StoryBundle,
    max_fuentes: int,
) -> list[SourceDoc]:
    docs: list[SourceDoc] = []
    for article in candidates:
        text = texts.get(article.id)
        if text is None or text.error or not text.blocks or not text.text_hash:
            continue
        docs.append(
            _doc_from_text(
                article,
                bundle.source_names.get(article.source_id, article.source_id),
                text,
            )
        )
        if len(docs) >= max_fuentes:
            break
    return docs


def _needs_extraction(
    text: models.ArticleText | None, now: datetime, min_intervalo_min: int
) -> bool:
    if text is None:
        return True
    if text.blocks and text.text_hash:
        return False
    if text.extracted_at and now - text.extracted_at < timedelta(
        minutes=min_intervalo_min
    ):
        return False
    return True


def _extract_article(
    conn,
    article: models.Article,
    source_name: str,
    now: datetime,
    fetch_html: FetchHtml | None,
    warnings: list[str],
) -> int:
    """Descarga y extrae un artículo; devuelve 1 si guarda texto utilizable."""
    if fetch_html is None:
        warnings.append("sin_descarga")
        return 0
    html, error = fetch_html(article)
    if error or not html:
        message = error or "página vacía"
        storage.mark_article_text_error(conn, article.id, message, (), now)
        warnings.append(f"descarga_fallida:{article.source_id}")
        return 0
    try:
        extracted = extract_html(html, article.url, medium=source_name)
    except NotAnArticle as exc:
        message = str(exc)
        warning = (
            ("muro_de_pago",)
            if "muro" in message.casefold()
            else ("sin_cuerpo",)
        )
        storage.mark_article_text_error(conn, article.id, message, warning, now)
        warnings.extend(warning)
        return 0
    except Exception as exc:
        _LOGGER.warning("Extracción fallida para %s: %s", article.url, exc)
        storage.mark_article_text_error(
            conn, article.id, str(exc)[:400], ("error_extraccion",), now
        )
        warnings.append("error_extraccion")
        return 0
    if "muro_de_pago" in extracted.warnings:
        storage.mark_article_text_error(
            conn, article.id, "muro_de_pago", ("muro_de_pago",), now
        )
        warnings.append("muro_de_pago")
        return 0
    blocks = tuple(
        models.TextBlock(kind=str(block.kind), text=str(block.text))
        for block in extracted.blocks
    )
    text_hash = hashlib.sha256(
        "\n".join(block.text for block in blocks).encode("utf-8")
    ).hexdigest()[:24]
    storage.save_article_text(
        conn,
        article.id,
        blocks,
        text_hash,
        extracted.method,
        extracted.warnings,
        now,
        headline=extracted.headline,
        standfirst=extracted.standfirst,
    )
    return 1


def _collect_docs(
    conn,
    bundle: models.StoryBundle,
    candidates: Sequence[models.Article],
    texts: dict[int, models.ArticleText],
    now: datetime,
    settings: Settings,
    fetch_html: FetchHtml | None,
    retry_errors: bool,
) -> tuple[list[SourceDoc], list[str], int]:
    params = settings.redaccion
    docs: list[SourceDoc] = []
    warnings: list[str] = []
    extracted_count = 0
    for article in candidates:
        text = texts.get(article.id)
        source_name = bundle.source_names.get(article.source_id, article.source_id)
        if text is not None and not text.error and text.blocks and text.text_hash:
            docs.append(_doc_from_text(article, source_name, text))
            if len(docs) >= params.max_fuentes:
                break
            continue
        should_try = text is None or (
            retry_errors
            and _needs_extraction(text, now, params.min_intervalo_min)
        )
        if should_try:
            extracted_count += _extract_article(
                conn, article, source_name, now, fetch_html, warnings
            )
            text = storage.article_text(conn, article.id)
            if (
                text is not None
                and not text.error
                and text.blocks
                and text.text_hash
            ):
                docs.append(_doc_from_text(article, source_name, text))
                if len(docs) >= params.max_fuentes:
                    break
                continue
        elif text is not None and text.error:
            if text.warnings:
                warnings.extend(text.warnings)
            else:
                warnings.append(f"sin_texto:{article.source_id}")
    return docs, warnings, extracted_count


def _may_attempt(
    existing: models.StoryRedaction | None,
    now: datetime,
    min_intervalo_min: int,
) -> bool:
    if existing is None:
        return True
    interval = timedelta(minutes=min_intervalo_min)
    stamps = [
        stamp
        for stamp in (existing.updated_at, existing.tried_at)
        if stamp is not None
    ]
    last = max(stamps) if stamps else None
    return last is None or now - last >= interval


def _sources_from_docs(
    docs: Sequence[SourceDoc],
) -> tuple[models.RedaccionSource, ...]:
    """Periódicos usados como fuente, en el orden del dosier [A], [B]…"""
    result: list[models.RedaccionSource] = []
    seen: set[str] = set()
    for doc in docs:
        if doc.source_id in seen:
            continue
        seen.add(doc.source_id)
        result.append(
            models.RedaccionSource(
                source_id=doc.source_id, source_name=doc.source_name
            )
        )
    return tuple(result)


def _substantial_change(
    existing: models.StoryRedaction | None,
    prompt_hash: str,
    model: str,
    docs: Sequence[SourceDoc],
    lead_source_id: str,
    params,
) -> bool:
    """¿Cambió la firma lo bastante como para volver a redactar?"""
    if existing is None or existing.state != "lista":
        return True
    if existing.prompt_hash != prompt_hash or existing.model != model:
        return True
    if lead_source_id != existing.lead_source_id:
        return True
    old_count = existing.source_count
    new_count = len(docs)
    if old_count <= 0:
        return True
    if new_count > old_count:
        return (new_count - old_count) / old_count >= params.regen_crecimiento
    if new_count < old_count:
        return True
    return _input_hash(prompt_hash, model, docs) != existing.input_hash


def process_pending(
    conn,
    ai: AIClient | None,
    settings: Settings,
    now: datetime,
    fetch_html: FetchHtml | None = None,
) -> models.RedaccionStats:
    """Detecta historias del top de portada y procesa su redacción pendiente."""
    params = settings.redaccion
    if not params.activada or ai is None or getattr(ai, "ready", True) is False:
        return models.RedaccionStats()
    if params.max_por_ciclo <= 0 or params.portada_top <= 0:
        return models.RedaccionStats()

    ranked = ranker.build_feed(
        conn, settings, "general", now, params.portada_top, 0
    )
    bundles = [item.bundle for item in ranked]
    if not bundles:
        return models.RedaccionStats()
    existing_by_story = storage.story_redactions(conn, [b.id for b in bundles])
    prompt_hash = prompt_fingerprint()
    model = _model_name(ai)

    generated = 0
    failed = 0
    extracted_total = 0
    processed = 0

    for bundle in bundles:
        if processed >= params.max_por_ciclo:
            break
        existing = existing_by_story.get(bundle.id)
        lead_source_id = bundle.articles[0].source_id if bundle.articles else ""
        candidates, texts = _candidates_for_story(
            conn, bundle, params.max_fuentes
        )
        cached_docs = _cached_docs(
            candidates, texts, bundle, params.max_fuentes
        )
        existing_lista = (
            existing is not None
            and existing.state == "lista"
            and bool(existing.headline)
            and bool(existing.standfirst)
            and bool(existing.paragraphs)
            and len(cached_docs) >= params.min_fuentes
        )
        same_model_prompt = (
            existing_lista
            and existing is not None
            and existing.prompt_hash == prompt_hash
            and existing.model == model
        )
        if existing_lista and same_model_prompt and existing is not None:
            has_uncached = any(article.id not in texts for article in candidates)
            if not has_uncached:
                if _input_hash(prompt_hash, model, cached_docs) == existing.input_hash:
                    if not existing.sources:
                        storage.update_story_redaction_sources(
                            conn, bundle.id, _sources_from_docs(cached_docs)
                        )
                    continue
                if not _substantial_change(
                    existing,
                    prompt_hash,
                    model,
                    cached_docs,
                    lead_source_id,
                    params,
                ):
                    continue
        if not _may_attempt(existing, now, params.min_intervalo_min):
            continue

        processed += 1
        retry_errors = not existing_lista
        docs, warnings, extracted = _collect_docs(
            conn,
            bundle,
            candidates,
            texts,
            now,
            settings,
            fetch_html,
            retry_errors,
        )
        extracted_total += extracted
        if len(docs) < params.min_fuentes:
            message = (
                f"Sin fuentes con texto completo ({len(docs)} de "
                f"{params.min_fuentes})"
            )
            storage.mark_story_redaction_failed(
                conn,
                bundle.id,
                prompt_hash,
                "",
                message,
                warnings,
                now,
            )
            failed += 1
            continue
        if existing_lista and not _substantial_change(
            existing,
            prompt_hash,
            model,
            docs,
            lead_source_id,
            params,
        ):
            continue
        input_hash = _input_hash(prompt_hash, model, docs)
        system, user = build_prompt(docs, settings)
        try:
            data = ai.chat_json(
                "redaccion", system, user, max_tokens=params.max_tokens
            )
        except AIError as exc:
            _LOGGER.warning("Redacción: la IA falló (%s)", exc)
            storage.mark_story_redaction_failed(
                conn,
                bundle.id,
                prompt_hash,
                input_hash,
                str(exc),
                warnings,
                now,
            )
            failed += 1
            continue
        try:
            headline, standfirst, paragraphs = parse_redaction(data)
        except RedaccionError as exc:
            storage.mark_story_redaction_failed(
                conn,
                bundle.id,
                prompt_hash,
                input_hash,
                str(exc),
                warnings,
                now,
            )
            failed += 1
            continue
        source = source_text(docs)
        fidelity_warnings = fidelity.check(
            source, [headline, standfirst, *paragraphs]
        )
        if fidelity_warnings:
            storage.mark_story_redaction_failed(
                conn,
                bundle.id,
                prompt_hash,
                input_hash,
                "Fidelidad: " + "; ".join(fidelity_warnings[:4]),
                [*warnings, *fidelity_warnings],
                now,
            )
            failed += 1
            continue
        saved_warnings = list(warnings)
        if params.verificar:
            try:
                _summary, verification_warnings = verificacion.verify(
                    ai,
                    source,
                    headline,
                    standfirst,
                    paragraphs,
                    params.max_tokens,
                )
            except (AIError, ValueError) as exc:
                _LOGGER.warning("Redacción: la verificación falló (%s)", exc)
                saved_warnings.append(f"verificacion_error:{str(exc)[:160]}")
            else:
                saved_warnings.extend(verification_warnings)
        storage.save_story_redaction(
            conn,
            bundle.id,
            headline,
            standfirst,
            paragraphs,
            model,
            prompt_hash,
            input_hash,
            saved_warnings,
            now,
            source_count=len(docs),
            lead_source_id=lead_source_id,
            sources=_sources_from_docs(docs),
        )
        generated += 1
    return models.RedaccionStats(
        generated=generated,
        failed=failed,
        extracted=extracted_total,
    )
