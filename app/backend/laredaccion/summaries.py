"""Elige la entradilla de una historia entre los resúmenes de sus medios.

Los RSS traen a veces el resumen cortado con «[…]» o con coletillas como
«Leer» o «Más información: …»; además el fetcher limita los resúmenes largos.
Se descartan los cortados y se usa el primer resumen completo en el orden de
los artículos de la historia (el del medio preferido primero). Si ninguno está
completo, solo se aprovecha un prefijo que acabe en frase completa.
"""

import re

SUMMARY_MAX_LEN = 500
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
_SENTENCE_END = re.compile(r"[.!?…](?:[\"»”')\]]*)(?=\s|$)")
_COMPLETE_END = re.compile(r"[.!?…][\"»”')\]]*$")
_MIN_SUMMARY = 50


def sentence_prefix(text: str, limit: int | None = None) -> str | None:
    """Prefijo hasta el último final de frase dentro de `limit`, o `None`."""
    window = text if limit is None else text[: max(0, limit)]
    last_end = 0
    for match in _SENTENCE_END.finditer(window):
        last_end = match.end()
    if last_end == 0:
        return None
    return window[:last_end].strip() or None


def _clean_value(text: str | None) -> str:
    value = " ".join(str(text or "").split())
    if not value:
        return ""
    value = _MORE_INFO.sub("", value)
    return _TRAILING.sub("", value).strip()


def _legacy_cut(value: str) -> bool:
    """Resumen cortado por el antiguo límite de 500 sin puntuación final."""
    return len(value) >= SUMMARY_MAX_LEN - 1 and not _COMPLETE_END.search(value)


def clean_summary(text: str | None) -> str | None:
    """Resumen completo y sin coletillas, o `None` si está cortado o vacío."""
    value = _clean_value(text)
    if not value or _TRUNCATED.search(value):
        return None
    if len(value) < _MIN_SUMMARY:
        return None
    if _legacy_cut(value) or _DANGLING.search(value):
        return None
    return value


def display_summary(text: str | None) -> str | None:
    """Resumen para mostrar en una ficha o medio, nunca cortado a medias.

    Limpia coletillas y, si el resumen venía cortado por «[…]», «…» o por el
    antiguo recorte a 500 caracteres, devuelve solo el prefijo que termina en
    frase completa (o `None` si no hay ninguna).
    """
    value = _clean_value(text)
    if not value:
        return None
    marker = _TRUNCATED.search(value)
    if marker:
        prefix = sentence_prefix(value[: marker.start()])
        return prefix if prefix and len(prefix) >= _MIN_SUMMARY else None
    if _legacy_cut(value) or _DANGLING.search(value):
        prefix = sentence_prefix(value)
        return prefix if prefix and len(prefix) >= _MIN_SUMMARY else None
    return value


def _trimmed_fallback(text: str | None) -> str | None:
    """Último recurso: prefijo completo anterior al corte, si lo hay."""
    value = _clean_value(text)
    if not value:
        return None
    marker = _TRUNCATED.search(value)
    if marker:
        value = value[: marker.start()]
    prefix = sentence_prefix(value)
    if not prefix or len(prefix) < _MIN_SUMMARY:
        return None
    return prefix


def best_summary(articles) -> str | None:
    """Primer resumen completo en el orden de `articles`, o prefijo completo."""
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
