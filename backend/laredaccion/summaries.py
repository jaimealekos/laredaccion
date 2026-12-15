"""Elige la entradilla de una historia entre los resúmenes de sus medios.

Los RSS traen a veces el resumen cortado con «[…]» o con coletillas como
«Leer» o «Más información: …». Se descartan esos y se usa el primer resumen
completo en el orden de los artículos de la historia (el del medio preferido
primero). Solo si ninguno está completo se recorta el menos malo.
"""

import re

_TRUNCATED = re.compile(r"\[…\]|\[\.\.\.\]|…|\.\.\.\s*$")
_TRAILING = re.compile(
    r"\s+(?:Leer más|Leer|Seguir leyendo|Sigue leyendo)\s*$", re.IGNORECASE
)
_MORE_INFO = re.compile(r"\s+Más información\s*:.*$", re.IGNORECASE)
_DANGLING = re.compile(
    r"\b(?:de|del|la|el|los|las|un|una|unos|unas|y|o|que|en|con|por|para|a|al)"
    r"\s*$",
    re.IGNORECASE,
)
_MIN_SUMMARY = 50


def clean_summary(text: str | None) -> str | None:
    """Resumen completo y sin coletillas, o `None` si está cortado o vacío."""
    value = " ".join(str(text or "").split())
    if not value:
        return None
    value = _MORE_INFO.sub("", value)
    value = _TRAILING.sub("", value).strip()
    if not value or _TRUNCATED.search(value):
        return None
    if len(value) < _MIN_SUMMARY:
        return None
    return value


def _trimmed_fallback(text: str | None) -> str | None:
    """Último recurso: quita el marcador de corte y la cola colgante."""
    value = " ".join(str(text or "").split())
    if not value:
        return None
    value = _MORE_INFO.sub("", value)
    value = _TRAILING.sub("", value).strip()
    value = _TRUNCATED.sub("", value)
    value = _DANGLING.sub("", value).strip(" .,;:")
    if len(value) < _MIN_SUMMARY:
        return None
    return value


def best_summary(articles) -> str | None:
    """Primer resumen completo en el orden de `articles`, o el menos cortado."""
    articles = list(articles or [])
    for article in articles:
        value = clean_summary(getattr(article, "summary", None))
        if value:
            return value
    by_length = sorted(
        articles,
        key=lambda article: len(getattr(article, "summary", None) or ""),
        reverse=True,
    )
    for article in by_length:
        value = _trimmed_fallback(getattr(article, "summary", None))
        if value:
            return value
    return None
