"""Clasificación de piezas de opinión: viñetas, editoriales e imagen entera.

Funciones puras: no leen la base de datos ni llaman a la IA. Las reglas se
aplican sobre la URL, el titular, la firma y el medio del artículo.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit

# Nombre del dibujante seguido de dos puntos: «El Roto: …».
_CARTOON_TITLE_NAMES = (
    "el roto",
    "peridis",
    "riki blanco",
    "flavita banana",
    "sciammarella",
)
_EDITORIAL_TITLE_PREFIXES = (
    "una lectora",
    "un lector",
    "las claves",
    "el submarino",
)
_EDITORIAL_MEDIA_DOMAINS = (
    "elpais.com",
    "okdiario.com",
    "expansion.com",
    "esdiario.com",
    "elplural.com",
)
_TRAILING_DOT = re.compile(r"\s+\.$")
_UUID = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_CLIP_PATH = re.compile(rf"^/clip/({_UUID})_[^/?#]+")
_PUBLICO_PATH = re.compile(r"^/files/[^/]+/uploads/(.*)$")
_ELDEBATE_PATH = re.compile(r"^/files/article_social/uploads/(.*)$")


def is_cartoon(article, cartoonists: Sequence[Mapping] = ()) -> bool:
    """¿El artículo es una viñeta de humor gráfico?"""
    url = str(getattr(article, "url", "") or "")
    lowered = url.lower()
    if "/vinetas/" in lowered or "/vineta-" in lowered:
        return True
    host = _host(url)
    if host and any(
        _host_matches(host, domain)
        for domain in ("eldiario.es", "infolibre.es")
    ):
        if "_131_" in lowered:
            return True
    title = str(getattr(article, "title", "") or "")
    name, colon, _rest = title.partition(":")
    if colon and normalize(name) in _CARTOON_TITLE_NAMES:
        return True
    if _starts_with_words(normalize(title), "hoy en barrio sauna"):
        return True
    author = normalize(_strip_trailing_dot(getattr(article, "author", "")))
    if author:
        source_id = getattr(article, "source_id", None)
        for entry in cartoonists or ():
            if not isinstance(entry, Mapping):
                continue
            if entry.get("source_id") != source_id:
                continue
            candidate = normalize(
                _strip_trailing_dot(str(entry.get("author") or ""))
            )
            if candidate and candidate == author:
                return True
    return False


def is_editorial(article, source_name: str | None) -> bool:
    """¿El artículo es un editorial (la postura del periódico)?"""
    if is_cartoon(article, ()):
        return False
    url = str(getattr(article, "url", "") or "")
    lowered = url.lower()
    title = normalize(getattr(article, "title", ""))
    for prefix in _EDITORIAL_TITLE_PREFIXES:
        if _starts_with_words(title, prefix):
            return False
    if "esradio." in lowered:
        return False
    parts = urlsplit(url)
    path = parts.path
    if "/libros/" in path.lower():
        return False

    author = normalize(_strip_trailing_dot(getattr(article, "author", "")))
    if author.startswith("editorial"):
        return True

    section = normalize(getattr(article, "section", ""))
    if _starts_with_words(section, "linea editorial"):
        return True

    segments = [segment.lower() for segment in path.split("/") if segment]
    if any(segment in ("editorial", "editoriales") for segment in segments):
        return True
    if any(segment == "linea-editorial" for segment in segments[:-1]):
        return True
    if "/opinion/editorial-" in path.lower():
        return True
    host = _host(url)
    if (
        host
        and _host_matches(host, "libertaddigital.com")
        and segments
        and segments[-1].startswith("editorial-")
    ):
        return True

    source = normalize(source_name or "")
    if author and source and author == source:
        host = _host(url)
        if host and "/opinion/" in path.lower():
            if any(
                _host_matches(host, domain)
                for domain in _EDITORIAL_MEDIA_DOMAINS
            ):
                return True
    return False


def full_cartoon_image(url: str) -> str:
    """Dirección de la viñeta entera a partir del recorte para redes."""
    if not isinstance(url, str) or not url:
        return url
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = parts.path

    if host in ("static.eldiario.es", "static.infolibre.es"):
        match = _CLIP_PATH.match(path)
        if match:
            return urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    f"/clip/{match.group(1)}_source-aspect-ratio_default_0.jpg",
                    parts.query,
                    parts.fragment,
                )
            )
        return url

    if host == "www.publico.es":
        match = _PUBLICO_PATH.match(path)
        if match:
            return urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    f"/uploads/{match.group(1)}",
                    parts.query,
                    parts.fragment,
                )
            )
        return url

    if host == "www.eldebate.com":
        match = _ELDEBATE_PATH.match(path)
        if match:
            return urlunsplit(
                (
                    parts.scheme,
                    "imagenes.eldebate.com",
                    f"/uploads/{match.group(1)}",
                    parts.query,
                    parts.fragment,
                )
            )
        return url

    return url


def normalize(value: object) -> str:
    """Minúsculas, sin tildes ni signos, con los espacios colapsados."""
    text = str(value or "")
    decomposed = unicodedata.normalize("NFKD", text)
    without_marks = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    ).casefold()
    words = re.findall(r"[a-z0-9]+", without_marks)
    return " ".join(words)


def _strip_trailing_dot(value: object) -> str:
    text = str(value or "").strip()
    return _TRAILING_DOT.sub("", text).strip()


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _starts_with_words(text: str, prefix: str) -> bool:
    if not text:
        return False
    normalized_prefix = normalize(prefix)
    return text == normalized_prefix or text.startswith(normalized_prefix + " ")
