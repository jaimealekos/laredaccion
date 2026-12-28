"""Redacción propia de las historias de portada con las pautas de Auténtico Estilete.

Toma las historias del top de la Portada general, extrae el texto completo
de hasta cinco fuentes distintas (bajo demanda y con caché), construye un
dosier etiquetado [A], [B]…, pide una única redacción a la IA (titular,
entradilla y cuerpo), valida fidelidad por código y guarda el resultado.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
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
from .estilete.textnorm import compare_key

_LOGGER = logging.getLogger(__name__)

FetchHtml = Callable[[models.Article], tuple[str | None, str | None]]
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_MAX_HEADLINE_WORDS = 15
# Si la IA no logra bajar de 15 palabras, se admite hasta aquí: es peor perder
# la redacción entera por una palabra de más.
_HARD_MAX_HEADLINE_WORDS = 17
# El prompt pide 50 palabras; por encima de este tope se manda acortar.
_MAX_STANDFIRST_WORDS = 60
_STANDFIRST_ATTEMPTS = 2
_HEADLINE_ATTEMPTS = 2
# Lo que cuenta como novedad de una historia, desde su último artículo.
_RECENT_WINDOW = timedelta(hours=24)
# Respuestas que se exigen por código en titular y entradilla. Las otras (qué,
# dónde, cómo) las pide el prompt, pero se dicen con palabras tan distintas que
# el control daría falsos avisos y gastaría llamadas para nada.
_REQUIRED_ANSWERS = {
    "quien": "quién",
    "cuando": "cuándo",
    "por_que": "por qué",
    "producto": "qué marca y producto",
    "acusacion": "de qué se le acusa",
}
# Parte de las palabras de una respuesta que tiene que leerse para darla por
# contada: la entradilla la resume, no la copia.
_ANSWER_COVERAGE = 0.34
_STEM_CHARS = 5
# «Este viernes» y «el 25 de diciembre» son la misma respuesta: para el cuándo
# basta con que el texto sitúe el hecho en el tiempo.
_TIME_REFERENCE = re.compile(
    r"\b(?:lunes|martes|miércoles|jueves|viernes|sábado|domingo|hoy|ayer|mañana|"
    r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|"
    r"noviembre|diciembre|nochebuena|navidad|(?:19|20)\d\d)\b",
    re.IGNORECASE,
)
_SCHEMA = (
    '{"headline": "<titular>", "standfirst": "<entradilla>", '
    '"paragraphs": ["<párrafo 1>", "..."]}'
)
_BAD_QUOTE_CHARS = "“”\""
_HEADLINE_REPAIR_SYSTEM = (
    "Eres editor de titulares de un diario. Reescribe el titular propuesto "
    "para que cumpla todo esto: como máximo 15 palabras (cuéntalas), sin "
    "cambiar ni inventar datos, sin preguntas y sin comillas, en una sola "
    "frase informativa que conserve el hecho principal y concrete el lugar "
    "con su nombre propio (Comunidad de Madrid, Cataluña, Málaga…): nunca "
    "«la región», «la provincia», «la comunidad», «la localidad», «el "
    "municipio», «la ciudad» ni «el país». Devuelve solo JSON con el esquema "
    '{"headline": "<titular de 15 palabras o menos>"}.'
)
_FIDELITY_REPAIR_ATTEMPTS = 2
_FIDELITY_REPAIR_SYSTEM = (
    "Eres editor de una agencia de noticias. Corrige la redacción propuesta "
    "para eliminar los avisos de fidelidad sin añadir datos nuevos:\n"
    "- cita_no_literal: toda cita entre comillas debe aparecer literalmente "
    "en las fuentes, palabra por palabra y en su idioma original. Si es una "
    "traducción o paráfrasis, quita las comillas y redáctala en estilo "
    "indirecto.\n"
    "- cifra_ausente: usa solo cifras presentes literalmente en las fuentes.\n"
    "Conserva el sentido y todo lo que la entradilla explica (qué, quién, "
    "cuándo, dónde, por qué y cómo), el titular de 15 palabras o menos y sin preguntas "
    "ni comillas, y concreta el lugar con su nombre propio (nunca «la "
    "región», «la provincia», «la comunidad»…). Devuelve solo JSON con este "
    f"esquema: {_SCHEMA}."
)
_QUOTE_PATTERNS = (
    re.compile(r"«([^»]*)»"),
    re.compile(r"“([^”]*)”"),
    re.compile(r'"([^"]*)"'),
)
_TURN_SYSTEM = (
    "Comparas dos versiones de la misma noticia, la de antes y la de ahora. "
    "Hay giro solo si AHORA cuenta un hecho nuevo que cambia el estado del "
    "asunto: una detención, una sentencia, una dimisión, un acuerdo, un "
    "desmentido, un salto importante en una cifra de víctimas, un desenlace. "
    "No hay giro si solo cambian la redacción, el enfoque, los detalles o "
    "las reacciones. Si lo hay, resume el hecho nuevo en una frase de 12 "
    "palabras como mucho, con verbo, sin valoraciones y solo con datos de "
    "AHORA. Responde solo JSON: "
    '{"giro": true o false, "novedad": "frase o vacío"}.'
)
_MAX_TURN_WORDS = 14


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
def _prompts() -> tuple[str, str]:
    """Instrucciones de la redacción y del arreglo de la entradilla."""
    base = Path(__file__).resolve().parent / "estilete" / "prompts"
    return (
        (base / "redaccion.md").read_text(encoding="utf-8").strip(),
        (base / "entradilla.md").read_text(encoding="utf-8").strip(),
    )


def prompt_fingerprint() -> str:
    """Huella de las instrucciones, que incluyen el esquema de salida."""
    return hashlib.sha256("\n\n".join(_prompts()).encode("utf-8")).hexdigest()[:16]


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
    user = dossier_text(
        docs,
        settings.redaccion.max_chars_fuente,
        settings.redaccion.max_chars_total,
    )
    return _prompts()[0], user


def source_text(docs: Sequence[SourceDoc]) -> str:
    """Todo el texto de las fuentes, para la comprobación de fidelidad."""
    parts = []
    for doc in docs:
        # El nombre del medio y la fecha del dosier también son datos de la
        # fuente: permiten atribuir «según 20minutos» sin falsos positivos.
        parts.extend([doc.source_name, doc.date or "", doc.headline, doc.standfirst or ""])
        parts.extend(block.text for block in doc.blocks)
    return "\n".join(part for part in parts if part)


def parse_redaction(
    data: object, max_headline_words: int = _MAX_HEADLINE_WORDS
) -> tuple[str, str, tuple[str, ...]]:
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
    clean_headline = _clean_headline(headline, max_headline_words)
    clean_standfirst = " ".join(standfirst.split())
    return clean_headline, clean_standfirst, tuple(clean_paragraphs)


def _clean_headline(
    value: object, max_words: int = _MAX_HEADLINE_WORDS
) -> str:
    """Valida el formato del titular y lo devuelve con espacios normalizados."""
    if not isinstance(value, str) or not value.strip():
        raise RedaccionError("Falta el titular de la redacción")
    clean = " ".join(value.split())
    if len(clean.split()) > max_words:
        raise RedaccionError(
            f"El titular tiene más de {max_words} palabras"
        )
    if "?" in clean or "¿" in clean:
        raise RedaccionError("El titular no puede ser una pregunta")
    if any(char in clean for char in _BAD_QUOTE_CHARS):
        raise RedaccionError("El titular no puede llevar comillas")
    vague = models.vague_place(clean)
    if vague:
        raise RedaccionError(
            f"El titular no concreta el lugar (dice «{vague}»)"
        )
    if not re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", clean):
        raise RedaccionError("El titular no tiene texto válido")
    return clean


def _repair_headline(
    ai, data: dict, max_tokens: int, reason: str | None = None
) -> str:
    """Pide corregir el titular cuando se pasa de palabras o no concreta el lugar."""
    original = str(data.get("headline") or "")
    standfirst = data.get("standfirst")
    paragraphs = data.get("paragraphs")
    body = ""
    if isinstance(paragraphs, list):
        body = "\n\n".join(
            str(paragraph)
            for paragraph in paragraphs[:3]
            if isinstance(paragraph, str) and paragraph.strip()
        )
    context = "\n\n".join(
        part
        for part in (
            f"Titular propuesto: {original}",
            f"Entradilla: {standfirst}" if isinstance(standfirst, str) else "",
            f"Cuerpo:\n{body}" if body else "",
            f"Aviso: {reason}" if reason else "",
            "Haz un titular nuevo de 13 palabras o menos.",
        )
        if part
    )
    last_error = RedaccionError(
        reason or f"El titular tiene más de {_MAX_HEADLINE_WORDS} palabras"
    )
    proposal = original
    tolerated: list[str] = []
    try:
        tolerated.append(_clean_headline(original, _HARD_MAX_HEADLINE_WORDS))
    except RedaccionError:
        pass  # El original no vale ni con el margen.
    for _attempt in range(_HEADLINE_ATTEMPTS):
        words = len(proposal.split())
        excess = max(0, words - _MAX_HEADLINE_WORDS)
        user = context
        if proposal != original:
            feedback = f"El intento anterior fue: {proposal!r}."
            if words > _MAX_HEADLINE_WORDS:
                feedback += f" Tiene {words} palabras; sobran {excess}."
            vague = models.vague_place(proposal)
            if vague:
                feedback += f" Sigue sin concretar el lugar (dice «{vague}»)."
            user += f"\n\n{feedback}"
        else:
            if words > _MAX_HEADLINE_WORDS:
                user += (
                    f"\n\nEl titular propuesto tiene {words} palabras; "
                    f"sobran {excess} para dejar como máximo {_MAX_HEADLINE_WORDS}."
                )
            vague = models.vague_place(proposal)
            if vague:
                user += (
                    f"\n\nEl titular propuesto no concreta el lugar (dice "
                    f"«{vague}»); cámbialo por el nombre propio del lugar que "
                    "conste en la entradilla o el cuerpo, sin inventar."
                )
        try:
            reply = ai.chat_json(
                "redaccion",
                _HEADLINE_REPAIR_SYSTEM,
                user,
                max_tokens=min(max_tokens, 300),
            )
        except AIError:
            if tolerated:
                break
            raise
        if not isinstance(reply, dict):
            last_error = RedaccionError("La corrección no devolvió un objeto JSON")
            continue
        candidate = reply.get("headline")
        try:
            return _clean_headline(candidate)
        except RedaccionError as exc:
            last_error = exc
            try:
                tolerated.append(
                    _clean_headline(candidate, _HARD_MAX_HEADLINE_WORDS)
                )
            except RedaccionError:
                pass  # Ni con el margen vale; se vuelve a pedir.
            if isinstance(candidate, str) and candidate.strip():
                proposal = " ".join(candidate.split())
            _LOGGER.info(
                "Redacción: corrección de titular rechazada (%s): %s",
                last_error,
                proposal[:140],
            )
    if tolerated:
        return min(tolerated, key=lambda text: len(text.split()))
    raise last_error


def _parse_ai_redaction(
    ai, data: object, params, max_headline_words: int = _MAX_HEADLINE_WORDS
) -> tuple[str, str, tuple[str, ...]]:
    """Valida la respuesta de la IA; corrige el titular si incumple formato."""
    try:
        return parse_redaction(data, max_headline_words)
    except RedaccionError as exc:
        message = str(exc)
        if not isinstance(data, dict) or not (
            f"más de {max_headline_words} palabras" in message
            or "no concreta el lugar" in message
        ):
            raise
        _LOGGER.info("Redacción: titular no válido (%s); se pide corrección", exc)
        repaired = _repair_headline(
            ai, data, params.max_tokens, reason=message
        )
        return parse_redaction(
            {**data, "headline": repaired}, _HARD_MAX_HEADLINE_WORDS
        )


def _stems(text: str) -> set[str]:
    """Raíces de las palabras con contenido y cifras, para comparar sin flexión."""
    words = (compare_key(word) for word in re.findall(r"\w+", text))
    return {
        word[:_STEM_CHARS] for word in words if len(word) > 3 or word.isdigit()
    }


def _proper_names(text: str) -> str:
    """Palabras con mayúscula, sin la que abre la frase si hay más nombres."""
    words = re.findall(r"\w+", text)
    names = [word for word in words if word[0].isupper()]
    if len(names) > 1 and names[0] == words[0]:
        names = names[1:]
    return " ".join(names)


def _missing_answers(answers: dict, text: str) -> list[str]:
    """Respuestas exigidas que constan en las fuentes y no se leen en el texto."""
    present = _stems(text)
    missing = []
    for key, label in _REQUIRED_ANSWERS.items():
        if key == "cuando" and _TIME_REFERENCE.search(text):
            continue
        answer = str(answers.get(key) or "")
        if key == "producto":
            # «Un aceite picante» no basta: tiene que leerse la marca.
            answer = _proper_names(answer) or answer
        expected = _stems(answer)
        if expected and len(expected & present) / len(expected) < _ANSWER_COVERAGE:
            missing.append(label)
    return missing


def _complete_standfirst(
    ai,
    data: object,
    headline: str,
    standfirst: str,
    source: str,
    max_tokens: int,
) -> str:
    """Arregla la entradilla solo si se deja una respuesta o es larga.

    El control es por código: si la primera redacción ya cumple, no se gasta
    otra llamada. Una propuesta solo sustituye a la que hay si pasa el control
    de fidelidad y mejora: menos respuestas ausentes y, a igualdad, menos
    palabras de más.
    """
    answers = data.get("respuestas") if isinstance(data, dict) else None
    if not isinstance(answers, dict):
        return standfirst

    def problems(text: str) -> tuple[list[str], int]:
        excess = len(text.split()) - _MAX_STANDFIRST_WORDS
        return _missing_answers(answers, f"{headline} {text}"), max(0, excess)

    best = standfirst
    missing, excess = problems(best)
    context = (
        f"TITULAR: {headline}\n\n"
        f"RESPUESTAS: {json.dumps(answers, ensure_ascii=False)}"
    )
    rejected = ""
    for _attempt in range(_STANDFIRST_ATTEMPTS):
        if not missing and not excess:
            break
        notice = []
        if missing:
            notice.append(f"Falta: {', '.join(missing)}.")
        if excess:
            notice.append(f"Tiene {len(best.split())} palabras: acórtala.")
        if rejected:
            notice.append(rejected)
        user = f"{context}\n\nENTRADILLA: {best}\n\nAVISO: {' '.join(notice)}"
        try:
            reply = ai.chat_json(
                "redaccion", _prompts()[1], user, max_tokens=max_tokens
            )
        except AIError as exc:
            _LOGGER.warning("Redacción: el arreglo de la entradilla falló (%s)", exc)
            break
        fixed = reply.get("standfirst") if isinstance(reply, dict) else None
        if not isinstance(fixed, str) or not fixed.strip():
            _LOGGER.warning("Redacción: el arreglo no devolvió entradilla")
            break
        fixed = " ".join(fixed.split())
        unfaithful = fidelity.check(source, [fixed])
        if unfaithful:
            rejected = (
                f"No vale tu propuesta anterior ({fixed}): no consta en las "
                f"fuentes {'; '.join(unfaithful)}."
            )
            continue
        fixed_missing, fixed_excess = problems(fixed)
        if (len(fixed_missing), fixed_excess) < (len(missing), excess):
            best, missing, excess = fixed, fixed_missing, fixed_excess
            rejected = ""
        else:
            rejected = f"No vale tu propuesta anterior ({fixed}): sigue igual."
    return best


def _repair_fidelity(
    ai,
    headline: str,
    standfirst: str,
    paragraphs: tuple[str, ...],
    fidelity_warnings: Sequence[str],
    source: str,
    max_tokens: int,
) -> object:
    """Pide a la IA una corrección que elimine los avisos de fidelidad."""
    current = json.dumps(
        {
            "headline": headline,
            "standfirst": standfirst,
            "paragraphs": list(paragraphs),
        },
        ensure_ascii=False,
    )
    warnings_text = "\n".join(f"- {warning}" for warning in fidelity_warnings)
    user = (
        f"Avisos de fidelidad:\n{warnings_text}\n\n"
        f"Fuentes:\n{source}\n\n"
        f"Redacción propuesta:\n{current}\n\n"
        "Devuelve la redacción corregida con el mismo JSON."
    )
    return ai.chat_json(
        "redaccion", _FIDELITY_REPAIR_SYSTEM, user, max_tokens=max_tokens
    )


def _strip_nonliteral_quotes(text: str, source_key: str) -> str:
    """Quita las comillas de citas que no están literales en las fuentes."""
    for pattern in _QUOTE_PATTERNS:
        def replace(match: re.Match) -> str:
            content = match.group(1)
            if not content.strip():
                return match.group(0)
            if compare_key(content) in source_key:
                return match.group(0)
            return content
        text = pattern.sub(replace, text)
    return text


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


def _has_text(text: models.ArticleText | None) -> bool:
    return bool(
        text is not None and not text.error and text.blocks and text.text_hash
    )


def _candidates_for_story(
    conn, bundle: models.StoryBundle, max_fuentes: int
) -> tuple[list[models.Article], dict[int, models.ArticleText]]:
    """Un artículo por medio, el más completo de los recientes.

    En una noticia que dura días, el texto más largo de un medio puede contar
    lo de hace una semana: van delante los medios con artículo en las últimas
    horas de la historia, y de cada uno solo se miran esos. Lo reciente que ya
    se sabe ilegible (muro de pago, descarga fallida) no tapa lo anterior.
    """
    texts = storage.article_texts(conn, [article.id for article in bundle.articles])
    groups: dict[str, list[models.Article]] = {}
    order: list[str] = []
    newest = max(
        (article.first_seen for article in bundle.articles), default=None
    )

    def _is_recent(article: models.Article) -> bool:
        text = texts.get(article.id)
        readable = text is None or _has_text(text)
        return readable and newest - article.first_seen <= _RECENT_WINDOW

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

    recent: list[models.Article] = []
    older: list[models.Article] = []
    for source_id in order:
        latest = [a for a in groups[source_id] if _is_recent(a)]
        if latest:
            recent.append(max(latest, key=_rank))
        else:
            older.append(max(groups[source_id], key=_rank))
    return [*recent, *older], texts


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


def _has_pending_candidate(
    candidates: Sequence[models.Article],
    texts: dict[int, models.ArticleText],
    max_fuentes: int,
) -> bool:
    """¿Hay alguna candidata sin intentar que pueda entrar en las fuentes usadas?

    Las que van después de las `max_fuentes` fuentes válidas ya no alteran el
    dosier y no deben consumir el turno del ciclo.
    """
    valid = 0
    for article in candidates:
        if valid >= max_fuentes:
            return False
        text = texts.get(article.id)
        if text is not None and not text.error and text.blocks and text.text_hash:
            valid += 1
            continue
        if text is None:
            return True
    return False


def _has_enough_news(
    existing: models.StoryRedaction, bundle: models.StoryBundle, growth: float
) -> bool:
    """¿Han publicado bastantes medios desde la última redacción?

    Solo cuentan los artículos nuevos. Que cambie el orden de los medios, o el
    que abre la historia, no aporta información y no justifica otra llamada;
    un prompt o un modelo nuevos tampoco: solo valen para lo nuevo.
    """
    known: set[str] = set()
    fresh: set[str] = set()
    for article in bundle.articles:
        is_new = article.first_seen > existing.updated_at
        (fresh if is_new else known).add(article.source_id)
    return len(fresh) >= max(1, math.ceil(growth * len(known)))


def _turn_text(
    ai,
    previous: models.StoryRedaction,
    headline: str,
    standfirst: str,
    paragraphs: Sequence[str],
) -> str | None:
    """Novedad de un giro aceptado al rehacer una redacción; o None."""
    user = (
        f"ANTES: {previous.headline}. {previous.standfirst}\n"
        f"AHORA: {headline}. {standfirst}"
    )
    try:
        data = ai.chat_json("giro", _TURN_SYSTEM, user)
    except AIError as exc:
        _LOGGER.warning("Redacción: el giro falló (%s)", exc)
        return None
    if not isinstance(data, dict) or data.get("giro") is not True:
        return None
    raw = data.get("novedad")
    if not isinstance(raw, str):
        return None
    novedad = " ".join(raw.split()).rstrip(". ")
    if not novedad or len(novedad.split()) > _MAX_TURN_WORDS:
        return None
    new_text = " ".join((headline, standfirst, *paragraphs))
    if fidelity.check(new_text, [novedad]):
        return None
    return novedad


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
    if params.max_por_ciclo <= 0:
        return models.RedaccionStats()

    ranked = ranker.build_feed(
        conn, settings, "general", now, settings.redaccion_top, 0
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
        previous = (
            existing
            if (
                existing is not None
                and existing.state == "lista"
                and existing.headline
                and existing.standfirst
            )
            else None
        )
        lead_source_id = bundle.articles[0].source_id if bundle.articles else ""
        candidates, texts = _candidates_for_story(
            conn, bundle, params.max_fuentes
        )
        cached_docs = _cached_docs(
            candidates, texts, bundle, params.max_fuentes
        )
        readable_sources = {
            article.source_id
            for article in bundle.articles
            if _has_text(texts.get(article.id))
        }
        existing_lista = (
            existing is not None
            and existing.state == "lista"
            and bool(existing.headline)
            and bool(existing.standfirst)
            and bool(existing.paragraphs)
            and len(readable_sources) >= params.min_fuentes
        )
        if existing_lista and existing is not None:
            unchanged = (
                _input_hash(existing.prompt_hash, existing.model, cached_docs)
                == existing.input_hash
            )
            if unchanged and not existing.sources:
                storage.update_story_redaction_sources(
                    conn, bundle.id, _sources_from_docs(cached_docs)
                )
            if not _has_enough_news(existing, bundle, params.regen_crecimiento):
                continue
            if unchanged and not _has_pending_candidate(
                candidates, texts, params.max_fuentes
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
        if existing_lista and existing is not None and (
            _input_hash(existing.prompt_hash, existing.model, docs)
            == existing.input_hash
        ):
            continue
        input_hash = _input_hash(prompt_hash, model, docs)
        system, user = build_prompt(docs, settings)
        source = source_text(docs)
        try:
            data = ai.chat_json(
                "redaccion", system, user, max_tokens=params.max_tokens
            )
            headline, standfirst, paragraphs = _parse_ai_redaction(
                ai, data, params
            )
            standfirst = _complete_standfirst(
                ai,
                data,
                headline,
                standfirst,
                source,
                params.max_tokens,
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
        fidelity_warnings = fidelity.check(
            source, [headline, standfirst, *paragraphs]
        )
        fidelity_notes: list[str] = []
        repair_turns = 0
        while fidelity_warnings and repair_turns < _FIDELITY_REPAIR_ATTEMPTS:
            repair_turns += 1
            try:
                repaired = _repair_fidelity(
                    ai,
                    headline,
                    standfirst,
                    paragraphs,
                    fidelity_warnings,
                    source,
                    params.max_tokens,
                )
                headline, standfirst, paragraphs = _parse_ai_redaction(
                    ai,
                    repaired,
                    params,
                    # Un titular ya admitido con margen no se vuelve a discutir.
                    max(_MAX_HEADLINE_WORDS, len(headline.split())),
                )
            except (AIError, RedaccionError) as exc:
                _LOGGER.warning(
                    "Redacción: corrección de fidelidad falló (%s)", exc
                )
                break
            fidelity_warnings = fidelity.check(
                source, [headline, standfirst, *paragraphs]
            )
        if fidelity_warnings and all(
            warning.startswith("cita_no_literal:")
            for warning in fidelity_warnings
        ):
            source_key = compare_key(source)
            headline = _strip_nonliteral_quotes(headline, source_key)
            standfirst = _strip_nonliteral_quotes(standfirst, source_key)
            paragraphs = tuple(
                _strip_nonliteral_quotes(paragraph, source_key)
                for paragraph in paragraphs
            )
            count = len(fidelity_warnings)
            fidelity_warnings = fidelity.check(
                source, [headline, standfirst, *paragraphs]
            )
            if not fidelity_warnings:
                fidelity_notes.append(
                    f"citas_no_literales_sin_comillas:{count}"
                )
                _LOGGER.info(
                    "Redacción: %d cita(s) no literal(es) pasan a estilo indirecto",
                    count,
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
        saved_warnings = [*warnings, *fidelity_notes]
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
        if previous is not None:
            turn = _turn_text(
                ai, previous, headline, standfirst, paragraphs
            )
            if turn is not None:
                storage.save_story_turn(conn, bundle.id, turn, now)
        generated += 1
    return models.RedaccionStats(
        generated=generated,
        failed=failed,
        extracted=extracted_total,
    )
