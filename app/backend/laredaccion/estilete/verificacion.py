"""Verificación opcional frase a frase de una redacción contra las fuentes."""

from __future__ import annotations

import re
from pathlib import Path

from .textnorm import compare_key

_PROBLEMS = ("no_consta", "contradice", "atribucion", "matiz")
_SEVERITIES = ("alta", "media")
_MAX_FINDINGS = 12
_EXTRA = (
    "\n\nCuando el TEXTO ORIGINAL reúna varias fuentes etiquetadas [A], [B]…, "
    "comprueba cada frase contra el conjunto: está sostenida si al menos una "
    "fuente la sostiene. Una versión de una parte debe seguir atribuida a quien "
    "la sostiene y no se pueden mezclar datos de fuentes distintas en una cita."
)
_SCHEMA = (
    '{"summary": "<frase>", "findings": [{"location": "headline|standfirst|<n>", '
    '"sentence": "<frase literal>", "problem": "no_consta|contradice|atribucion|matiz", '
    '"severity": "alta|media", "explanation": "<frase>"}]}'
)


def instructions() -> str:
    """Instrucciones de verificación adaptadas a un dosier multi-fuente."""
    path = Path(__file__).resolve().parent / "prompts" / "verificacion.md"
    return path.read_text(encoding="utf-8").strip() + _EXTRA


def build_messages(
    source: str,
    headline: str,
    standfirst: str,
    paragraphs: tuple[str, ...],
) -> tuple[str, str]:
    """Mensajes de sistema y usuario con el original y la reescritura."""
    body = "\n\n".join(
        f"[{number}] {paragraph}"
        for number, paragraph in enumerate(paragraphs, start=1)
    )
    rewritten = "\n".join(
        [
            f"TITULAR: {headline}",
            f"ENTRADILLA: {standfirst}",
            "",
            body,
        ]
    )
    user = f"TEXTO ORIGINAL:\n{source}\n\nREESCRITURA:\n{rewritten}"
    system = (
        f"{instructions()}\n\nDevuelve SOLO JSON con este esquema: {_SCHEMA}."
    )
    return system, user


def _location_text(
    location: object,
    headline: str,
    standfirst: str,
    paragraphs: tuple[str, ...],
) -> str | None:
    if location == "headline":
        return headline
    if location == "standfirst":
        return standfirst
    if (
        isinstance(location, int)
        and not isinstance(location, bool)
        and 1 <= location <= len(paragraphs)
    ):
        return paragraphs[location - 1]
    return None


def parse_reply(
    data: object,
    headline: str,
    standfirst: str,
    paragraphs: tuple[str, ...],
) -> tuple[str, tuple[str, ...]]:
    """Valida la respuesta y devuelve avisos de los hallazgos sostenidos."""
    if not isinstance(data, dict):
        raise ValueError("La verificación no devolvió un objeto JSON")
    summary = data.get("summary")
    if not isinstance(summary, str):
        raise ValueError("La verificación no trae resumen")
    raw_findings = data.get("findings")
    if not isinstance(raw_findings, list):
        raise ValueError("La verificación no trae hallazgos")
    warnings: list[str] = []
    for raw in raw_findings[:_MAX_FINDINGS]:
        if not isinstance(raw, dict):
            raise ValueError("La verificación trae un hallazgo inválido")
        sentence = raw.get("sentence")
        problem = raw.get("problem")
        severity = raw.get("severity")
        explanation = raw.get("explanation")
        if not isinstance(sentence, str) or not sentence.strip():
            raise ValueError("La verificación trae una frase vacía")
        if problem not in _PROBLEMS or severity not in _SEVERITIES:
            raise ValueError("La verificación trae un problema o gravedad inválidos")
        if not isinstance(explanation, str):
            raise ValueError("La verificación trae una explicación inválida")
        location = raw.get("location")
        if isinstance(location, str) and location not in ("headline", "standfirst"):
            location = None
        target = _location_text(location, headline, standfirst, paragraphs)
        if target is None:
            continue
        key = compare_key(sentence)
        if not key or key not in compare_key(target):
            continue
        clean = " ".join(sentence.split())
        detail = " ".join(explanation.split())
        warning = f"verificacion:{severity}:{problem}:{clean[:80]}"
        if detail:
            warning += f" ({detail[:120]})"
        if warning not in warnings:
            warnings.append(warning)
    return summary, tuple(warnings)


def verify(
    ai,
    source: str,
    headline: str,
    standfirst: str,
    paragraphs: tuple[str, ...],
    max_tokens: int,
) -> tuple[str, tuple[str, ...]]:
    """Llama a la IA para verificar la redacción y filtra los hallazgos."""
    system, user = build_messages(source, headline, standfirst, paragraphs)
    data = ai.chat_json(
        "redaccion_verificacion", system, user, max_tokens=max_tokens
    )
    return parse_reply(data, headline, standfirst, paragraphs)
