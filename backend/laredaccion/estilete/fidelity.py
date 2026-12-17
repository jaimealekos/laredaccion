"""Comprobación sin IA de que un texto reescrito no inventa cifras ni citas."""

from __future__ import annotations

import re

from .textnorm import compare_key

# Una cifra es una secuencia de dígitos con separadores decimales o de millar.
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Cada tipo de comillas se empareja por separado; un tramo sin cerrar no casa.
_QUOTE_PATTERNS = (
    re.compile(r"«([^»]*)»"),
    re.compile(r"“([^”]*)”"),
    re.compile(r'"([^"]*)"'),
)
_MIN_QUOTE_WORDS = 1
_MAX_QUOTE_PREVIEW = 60


def _normalize_number(token: str) -> str:
    """Devuelve la cifra sin separadores de millar y con el decimal escrito con coma."""
    parts = re.split(r"[.,]", token)
    head = parts[0]
    # Un primer grupo de 1 a 3 dígitos sin cero inicial seguido solo de grupos de 3: millares.
    is_thousands = (
        len(parts) > 1
        and len(head) <= 3
        and not head.startswith("0")
        and all(len(part) == 3 for part in parts[1:])
    )
    if len(parts) == 1 or is_thousands:
        return _strip_leading_zeros("".join(parts))
    return f"{_strip_leading_zeros(''.join(parts[:-1]))},{parts[-1]}"


def _strip_leading_zeros(digits: str) -> str:
    """Quita los ceros a la izquierda de la parte entera ("08" y "8" son la misma cifra)."""
    return digits.lstrip("0") or "0"


def numbers(text: str) -> set[str]:
    """Devuelve las cifras del texto normalizadas."""
    return {_normalize_number(match.group()) for match in _NUMBER.finditer(text)}


def quotes(text: str) -> list[str]:
    """Devuelve, en orden, las citas no vacías."""
    found: list[tuple[int, str]] = []
    for pattern in _QUOTE_PATTERNS:
        for match in pattern.finditer(text):
            content = match.group(1)
            if len(content.split()) >= _MIN_QUOTE_WORDS:
                found.append((match.start(), content))
    found.sort(key=lambda item: item[0])
    return [content for _, content in found]


def check(source: str, rewritten: list[str]) -> tuple[str, ...]:
    """Devuelve los avisos de cifras ausentes y citas no literales, sin repetir."""
    text = " ".join(rewritten)
    warnings: list[str] = []

    source_numbers = numbers(source)
    seen: set[str] = set()
    for match in _NUMBER.finditer(text):
        normalized = _normalize_number(match.group())
        if normalized in source_numbers or normalized in seen:
            continue
        seen.add(normalized)
        warnings.append(f"cifra_ausente: {normalized}")

    source_key = compare_key(source)
    for quote in quotes(text):
        warning = f"cita_no_literal: {quote[:_MAX_QUOTE_PREVIEW]}"
        if compare_key(quote) not in source_key and warning not in warnings:
            warnings.append(warning)

    return tuple(warnings)
