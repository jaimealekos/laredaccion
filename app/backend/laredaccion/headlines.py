"""Titulares generados por IA a partir de los titulares de todos los medios.

Solo se guarda un titular que no añada datos que no estén en los titulares de
origen: se comparan números y nombres propios. Un intento fallido se anota para
no repetirlo hasta que pase el intervalo configurado.
"""

import logging
import math
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta

from . import models, storage
from .ai_client import AIClient, AIError
from .config import Settings

_LOGGER = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"\d+(?:[.,:'\-]\d+)*")
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
_BAD_QUOTES = "«»\"“”'‘’"
_MAX_SOURCES_IN_PROMPT = 20

_SYSTEM_PROMPT = (
    "Eres el editor jefe de una agencia de noticias. Escribes un titular "
    "único y fáctico combinando los titulares de varios medios: no copies "
    "el primero ni te quedes con el hecho más genérico. Incluye el hecho "
    "principal y los datos que identifiquen al protagonista (nombre y, si "
    "aparece, cargo, equipo, profesión o relación) y la circunstancia que "
    "distinga el caso (maniatado, herido, detenido, joyas...). Las comillas "
    "de los titulares suelen aclarar quién es alguien: conserva el dato y "
    "quita solo las comillas. No empieces por «La Policía investiga» si hay "
    "un hecho más directo. No añadas datos que no estén en los titulares. "
    "Estructura: sujeto, verbo y complemento; presente y voz activa; sin "
    "adjetivos valorativos, sin clickbait y sin preguntas. Entre 10 y 18 "
    "palabras, solo las necesarias. Responde a las 5W que quepan (qué, quién, "
    "dónde y cuándo; por qué o cómo si consta) y concreta el lugar con su "
    "nombre propio: nunca «la región», «la provincia», «la comunidad», «la "
    "localidad», «el municipio», «la ciudad» ni «el país»; escribe Comunidad "
    "de Madrid, Cataluña, Málaga, España… Si el dónde no consta con nombre, "
    "omítelo. Ejemplo: «El Gobierno aprueba la ley de vivienda tras meses de "
    "negociación». En castellano. Si los titulares "
    "no permiten un titular fáctico, devuelve una cadena vacía para ese "
    "id. Responde solo JSON con el esquema "
    '{"titulares": [{"id": <int>, "titular": <texto>}]}.'
)


def facts(titles: Iterable[str] | str) -> set[str]:
    """Números y nombres propios normalizados de una lista de titulares."""
    if isinstance(titles, str):
        titles = [titles]
    result: set[str] = set()
    for title in titles:
        result.update(_NUMBER_RE.findall(title))
        words = _WORD_RE.findall(title)
        for word in words[1:]:
            if len(word) < 3 or not word[0].isupper():
                continue
            result.add(_normalize(word))
    return result


def needs_title(
    state: models.HeadlineCandidate | Mapping, now: datetime, settings: Settings
) -> bool:
    """¿Hace falta generar o regenerar el titular de esta historia?"""
    gen_title = _get(state, "gen_title")
    gen_title_at = _get(state, "gen_title_at")
    gen_title_tried_at = _get(state, "gen_title_tried_at")
    interval = timedelta(minutes=settings.headline_min_interval_min)
    if not gen_title:
        # Un primer intento fallido no se repite hasta pasado el intervalo.
        return gen_title_tried_at is None or now - gen_title_tried_at >= interval
    if (
        gen_title_tried_at is not None
        and gen_title_at is not None
        and gen_title_tried_at > gen_title_at
        and now - gen_title_tried_at < interval
    ):
        return False

    if gen_title_at is not None and now - gen_title_at < interval:
        return False

    previous = _get(state, "gen_title_sources") or 0
    threshold = math.ceil(previous * (1 + settings.headline_regen_growth))
    if _get(state, "n_sources", 0) >= threshold:
        return True

    current_facts = facts(_state_titles(state))
    return bool(current_facts - set(_get(state, "gen_title_facts", ())))


def validate(
    title: str,
    source_titles: Sequence[str],
    settings: Settings | None = None,
) -> str | None:
    """Titular limpio, o `None` si no es fáctico o no cumple el formato."""
    effective = settings or Settings()
    cleaned = " ".join(title.split()).rstrip(".…").rstrip()
    if not cleaned:
        return None
    if len(cleaned.split()) > effective.headline_max_words:
        return None
    if any(char in cleaned for char in _BAD_QUOTES):
        return None
    if "?" in cleaned or "¿" in cleaned:
        return None
    if models.vague_place(cleaned):
        return None

    allowed = _numbers(source_titles)
    if _numbers(cleaned) - allowed:
        return None
    # Un nombre propio que no sale en ningún titular de origen es un dato añadido.
    if _names(cleaned) - _words(source_titles):
        return None
    return cleaned


def generate_titles(
    conn, ai: AIClient | None, settings: Settings, now: datetime
) -> int:
    """Genera y guarda los titulares pendientes; devuelve cuántos guardó."""
    if ai is None or getattr(ai, "ready", True) is False:
        return 0

    since = now - timedelta(hours=settings.feed_window_hours)
    raw_candidates = [
        candidate
        for candidate in storage.headline_candidates(
            conn, since, settings.headline_min_sources
        )
        if needs_title(candidate, now, settings)
    ]
    redactions = storage.story_redactions(
        conn, [candidate.id for candidate in raw_candidates]
    )
    candidates = [
        candidate
        for candidate in raw_candidates
        if redactions.get(candidate.id) is None
        or redactions[candidate.id].state != "lista"
    ]
    candidates.sort(key=lambda item: (-item.n_sources, -item.id))
    candidates = candidates[: settings.headline_max_per_cycle]

    saved = 0
    batch_size = settings.headline_batch_size
    for start in range(0, len(candidates), batch_size):
        batch = candidates[start : start + batch_size]
        system, user = build_prompt(batch)
        try:
            data = ai.chat_json("titulares", system, user)
        except AIError as exc:
            _LOGGER.warning(
                "Titulares generados: la IA falló (%s); "
                "este lote se reintentará pasado el intervalo",
                exc,
            )
            for candidate in batch:
                storage.mark_headline_tried(conn, candidate.id, now)
            break

        parsed = parse_titles_response(data, len(batch))
        for index, candidate in enumerate(batch):
            source_titles = [
                source.title
                for source in candidate.sources[:_MAX_SOURCES_IN_PROMPT]
            ]
            title = validate(
                parsed.get(index, ""), source_titles, settings
            )
            if title is None:
                storage.mark_headline_tried(conn, candidate.id, now)
                continue
            storage.save_generated_title(
                conn,
                candidate.id,
                title,
                now,
                candidate.n_sources,
                sorted(facts(source_titles)),
            )
            saved += 1
    return saved


def build_prompt(
    candidates: Sequence[models.HeadlineCandidate],
) -> tuple[str, str]:
    """Mensajes de sistema y usuario para un lote de historias."""
    lines = [
        "Genera un titular para cada historia a partir de los titulares de "
        "sus medios.",
        "",
    ]
    for index, candidate in enumerate(candidates):
        lines.append(f"{index}.")
        for source in candidate.sources[:_MAX_SOURCES_IN_PROMPT]:
            lines.append(f"   - {source.source_name}: {source.title}")
        lines.append("")
    lines.append(
        'Devuelve {"titulares": [{"id": <número>, "titular": <texto>}]}.'
    )
    return _SYSTEM_PROMPT, "\n".join(lines)


def parse_titles_response(data: dict, count: int) -> dict[int, str]:
    """Titulares por índice de historia; ignora ids inválidos o booleanos."""
    result: dict[int, str] = {}
    if not isinstance(data, dict):
        return result
    items = data.get("titulares")
    if not isinstance(items, list):
        return result
    for item in items:
        if not isinstance(item, dict):
            continue
        index = item.get("id")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or index < 0
            or index >= count
        ):
            continue
        title = item.get("titular")
        if not isinstance(title, str):
            continue
        result.setdefault(index, title)
    return result


def _state_titles(state: models.HeadlineCandidate | Mapping) -> list[str]:
    sources = _get(state, "sources")
    if sources:
        return [
            source if isinstance(source, str) else _get(source, "title", "")
            for source in sources[:_MAX_SOURCES_IN_PROMPT]
        ]
    titles = _get(state, "titles")
    return list(titles or ())


def _get(state, name: str, default=None):
    if isinstance(state, Mapping):
        return state.get(name, default)
    return getattr(state, name, default)


def _numbers(titles: Iterable[str] | str) -> set[str]:
    if isinstance(titles, str):
        titles = [titles]
    result: set[str] = set()
    for title in titles:
        result.update(_NUMBER_RE.findall(title))
    return result


def _names(title: str) -> set[str]:
    """Posibles nombres propios del titular generado, normalizados.

    Incluye la primera palabra: en un titular «sujeto + verbo» suele ser el
    sujeto. Si es una palabra corriente que no sale en los orígenes, el titular
    se descarta y se sigue mostrando el del medio (más prudente que inventar).
    """
    names = {fact for fact in facts(title) if not _NUMBER_RE.fullmatch(fact)}
    words = _WORD_RE.findall(title)
    if words and len(words[0]) >= 3:
        names.add(_normalize(words[0]))
    return names


def _words(titles: Iterable[str]) -> set[str]:
    """Todas las palabras de los titulares, normalizadas y sin mayúsculas."""
    return {
        _normalize(word)
        for title in titles
        for word in _WORD_RE.findall(title)
    }


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return without_accents.casefold()
