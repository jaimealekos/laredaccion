"""Filtro de «Lo que casi nadie cuenta»: ¿la historia cuenta un hecho nuevo?

La nota de trascendencia mide el asunto, así que un análisis o una acusación de
un solo medio puntúa alto. La IA marca las que dan un hecho concreto con fuente
identificable; solo esas salen en la franja. Cada historia se mira una vez.
"""

import logging
from collections.abc import Mapping
from datetime import datetime

from . import models, outlook, storage, summaries
from .ai_client import AIError
from .config import Settings

_LOGGER = logging.getLogger(__name__)

# Historias por ciclo: van todas en una llamada.
_MAX_PER_CYCLE = 40
# Solo vale lo marcado en todas las pasadas: en las dudosas la IA se contradice.
_PASSES = 2
_MAX_TITLE_CHARS = 200
_MAX_SUMMARY_CHARS = 300

_SYSTEM_PROMPT = (
    "Seleccionas noticias para una sección de hechos importantes que casi "
    "ningún medio ha contado. De cada noticia recibes titular y entradilla. "
    "Marca solo las que cumplen todo:\n"
    "1. Cuentan un hecho nuevo y concreto: una decisión, norma, sentencia, "
    "dato, informe, ataque, acuerdo o descubrimiento que acaba de ocurrir o "
    "de publicarse.\n"
    "2. El hecho lo da una fuente identificable (organismo, tribunal, "
    "gobierno, empresa, organización, estudio) o es un suceso público "
    "comprobable.\n"
    "3. El titular lo enuncia de forma literal, sin juicio ni insinuación "
    "del medio.\n"
    "No marques: análisis, balances del año, repasos, perspectivas, "
    "reportajes sin hecho nuevo; opinión; acusaciones o interpretaciones "
    "contra un partido o una persona que hace el propio medio; declaraciones "
    "y críticas de políticos; luchas internas de partidos o fuentes "
    "anónimas; una cita como único contenido. En caso de duda, no la "
    "marques.\n"
    "Aplica el mismo criterio a todos los partidos y medios. Responde solo "
    'JSON: {"hechos": [índices de las marcadas]}.'
)


def check_pending(conn, ai, settings: Settings, now: datetime) -> int:
    """Mira las candidatas a la franja sin revisar y devuelve cuántas guardó."""
    if ai is None or getattr(ai, "ready", True) is False:
        return 0
    bundles = [
        item.bundle
        for item in outlook.candidates(conn, settings, now)
    ]
    checked = storage.fact_marks(conn, [bundle.id for bundle in bundles])
    pending = [
        bundle for bundle in bundles if bundle.id not in checked
    ][:_MAX_PER_CYCLE]
    if not pending:
        return 0
    user = "\n".join(
        f"{index}: {_text(bundle)}" for index, bundle in enumerate(pending)
    )
    chosen = {str(index) for index in range(len(pending))}
    for _ in range(_PASSES):
        marked = _ask(ai, user)
        if marked is None:
            return 0
        chosen &= marked
    storage.save_fact_marks(
        conn,
        {
            bundle.id: str(index) in chosen
            for index, bundle in enumerate(pending)
        },
    )
    return len(pending)


def _ask(ai, user: str) -> set[str] | None:
    """Índices marcados en una pasada; None si la IA falla o no los da."""
    try:
        data = ai.chat_json("hechos", _SYSTEM_PROMPT, user)
    except AIError as exc:
        _LOGGER.warning(
            "Hechos: la IA falló (%s); se reintentará en otro ciclo", exc
        )
        return None
    marked = data.get("hechos") if isinstance(data, Mapping) else None
    if not isinstance(marked, list):
        _LOGGER.warning(
            "Hechos: respuesta de la IA sin la lista «hechos»; se "
            "reintentará en otro ciclo"
        )
        return None
    return {str(index).strip() for index in marked}


def _text(bundle: models.StoryBundle) -> str:
    """Titular y entradilla originales, en una sola línea."""
    summary = summaries.best_summary(bundle.articles) or ""
    text = f"{bundle.title[:_MAX_TITLE_CHARS]} — {summary[:_MAX_SUMMARY_CHARS]}"
    return " ".join(text.split())
