"""Limpieza de texto para mostrarlo y generación de claves de comparación."""

from __future__ import annotations

import html
import re
import unicodedata

# Espacios especiales que se convierten en un espacio normal (paso 3).
_SPACES_TO_NORMALIZE = re.compile("[\u00a0\u2007\u2009\u202f\t\f\v]")
# Caracteres invisibles que se eliminan por completo (paso 4).
_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
# Separadores de línea reconocidos (paso 5).
_LINE_SEPARATORS = re.compile("\r\n|\r|\n|\u2028|\u2029")
_RUNS_OF_SPACES = re.compile(" +")
# Hay medios con entidades dobles; más de tres pasadas no aporta nada.
_MAX_UNESCAPE_PASSES = 3


def clean_text(text: str) -> str:
    """Devuelve el texto sin entidades HTML, con espacios normalizados y líneas limpias."""
    cleaned = text
    for _ in range(_MAX_UNESCAPE_PASSES):
        unescaped = html.unescape(cleaned)
        if unescaped == cleaned:
            break
        cleaned = unescaped

    cleaned = unicodedata.normalize("NFC", cleaned)
    cleaned = _SPACES_TO_NORMALIZE.sub(" ", cleaned)
    cleaned = _INVISIBLE.sub("", cleaned)

    lines = (_RUNS_OF_SPACES.sub(" ", line).strip() for line in _LINE_SEPARATORS.split(cleaned))
    return "\n".join(line for line in lines if line)


def compare_key(text: str) -> str:
    """Devuelve una clave sin tildes, mayúsculas, espacios ni signos para comparar textos."""
    normalized = unicodedata.normalize("NFKD", clean_text(text))
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    return "".join(char for char in without_marks.casefold() if char.isalnum())
