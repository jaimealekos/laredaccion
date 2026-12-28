"""Tarjeta de compartición y metadatos sociales de la página HTML.

Módulo puro: no conoce FastAPI ni la base de datos. Toma el JSON de una
historia o los datos de la web y devuelve el `index.html` con las etiquetas
Open Graph y Twitter, los enlaces relativos pasados a absolutos y el título
de la página.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_GENERAL_DESCRIPTION = "Las noticias del día, en todos los medios"
_HOUSE_IMAGE_PATH = "/icons/compartir.png"
_MAX_DESCRIPTION = 200
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_TITLE_RE = re.compile(r"<title\b[^>]*>.*?</title>", re.IGNORECASE | re.DOTALL)
_HEAD_END_RE = re.compile(r"</head\s*>", re.IGNORECASE)
_ATTR_RE = re.compile(r"""(\b(?:href|src)\s*=\s*)(["'])([^"']*)\2""", re.IGNORECASE)


@dataclass(frozen=True)
class Card:
    """Metadatos de una página para compartir en redes."""

    title: str
    description: str
    url: str
    image: str
    kind: str


def _escape(value: str) -> str:
    return html.escape(str(value), quote=True)


def _collapse(text: str) -> str:
    return " ".join(str(text).split())


def _clip_description(text: str) -> str:
    collapsed = _collapse(text)
    if len(collapsed) <= _MAX_DESCRIPTION:
        return collapsed
    cut = collapsed[:_MAX_DESCRIPTION]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip() + "…"


def _base_url(public_url: str) -> str:
    return str(public_url).rstrip("/")


def _house_image(public_url: str) -> str:
    return f"{_base_url(public_url)}{_HOUSE_IMAGE_PATH}"


def _absolute_url(value: str, public_url: str) -> str:
    if _SCHEME_RE.match(value):
        return value
    if value.startswith("//"):
        return f"{urlsplit(public_url).scheme}:{value}"
    base = _base_url(public_url)
    if value.startswith("/"):
        parts = urlsplit(base)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}{value}"
        return f"{base}{value}"
    return f"{base}/{value}"


def _non_empty(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _redaction(payload: dict) -> dict | None:
    redaction = payload.get("redaccion")
    if not isinstance(redaction, dict):
        return None
    if not _non_empty(redaction.get("headline")):
        return None
    if not _non_empty(redaction.get("standfirst")):
        return None
    paragraphs = redaction.get("paragraphs")
    if not isinstance(paragraphs, list) or not paragraphs:
        return None
    return redaction


def _generated_title(payload: dict) -> str | None:
    generated = payload.get("generated_title")
    if not isinstance(generated, dict):
        return None
    text = generated.get("text")
    return text if _non_empty(text) else None


def _display_title(payload: dict) -> str:
    redaction = _redaction(payload)
    if redaction is not None:
        return str(redaction["headline"])
    generated = _generated_title(payload)
    if generated is not None:
        return generated
    title = payload.get("title")
    if isinstance(title, str):
        return title
    lead = payload.get("lead")
    if isinstance(lead, dict) and isinstance(lead.get("title"), str):
        return lead["title"]
    return ""


def _display_standfirst(payload: dict) -> str:
    redaction = _redaction(payload)
    if redaction is not None:
        return str(redaction["standfirst"])
    summary = payload.get("summary")
    if isinstance(summary, str) and summary:
        return summary
    lead = payload.get("lead")
    if isinstance(lead, dict):
        lead_summary = lead.get("summary")
        if isinstance(lead_summary, str) and lead_summary:
            return lead_summary
    return ""


def story_card(payload: dict, public_url: str) -> Card:
    """Tarjeta de una noticia a partir del JSON de `_story_payload`."""
    title = _collapse(_display_title(payload))
    description = _clip_description(
        _display_standfirst(payload) or _GENERAL_DESCRIPTION
    )
    photos = payload.get("photos")
    image = None
    if isinstance(photos, list) and photos:
        first = photos[0]
        if isinstance(first, dict):
            url = first.get("url")
            if _non_empty(url):
                image = _absolute_url(url, public_url)
    if image is None:
        image = _house_image(public_url)
    story_id = payload.get("id")
    return Card(
        title=title,
        description=description,
        url=f"{_base_url(public_url)}/historia/{story_id}",
        image=image,
        kind="article",
    )


def site_card(public_url: str) -> Card:
    """Tarjeta general de la web."""
    base = _base_url(public_url)
    return Card(
        title="La Redacción",
        description=_GENERAL_DESCRIPTION,
        url=f"{base}/",
        image=_house_image(public_url),
        kind="website",
    )


def _meta_tags(card: Card) -> str:
    house_image = card.kind == "website" or card.image.endswith(
        _HOUSE_IMAGE_PATH
    )
    tags = [
        f'<meta name="description" content="{_escape(card.description)}">',
        f'<link rel="canonical" href="{_escape(card.url)}">',
        '<meta property="og:site_name" content="La Redacción">',
        '<meta property="og:locale" content="es_ES">',
        f'<meta property="og:type" content="{_escape(card.kind)}">',
        f'<meta property="og:title" content="{_escape(card.title)}">',
        f'<meta property="og:description" content="{_escape(card.description)}">',
        f'<meta property="og:url" content="{_escape(card.url)}">',
        f'<meta property="og:image" content="{_escape(card.image)}">',
    ]
    if house_image:
        tags.extend(
            [
                '<meta property="og:image:width" content="1200">',
                '<meta property="og:image:height" content="630">',
            ]
        )
    tags.extend(
        [
            '<meta name="twitter:card" content="summary_large_image">',
            f'<meta name="twitter:title" content="{_escape(card.title)}">',
            f'<meta name="twitter:description" content="{_escape(card.description)}">',
            f'<meta name="twitter:image" content="{_escape(card.image)}">',
        ]
    )
    return "\n  ".join(tags)


def _absolute_attributes(markup: str) -> str:
    def replace(match: re.Match) -> str:
        prefix, quote, value = match.groups()
        if (
            not value
            or value.startswith("#")
            or value.startswith("/")
            or _SCHEME_RE.match(value)
        ):
            return match.group(0)
        return f"{prefix}{quote}/{value}{quote}"

    return _ATTR_RE.sub(replace, markup)


def render(index_html: str, card: Card) -> str:
    """Devuelve `index_html` con el título y las etiquetas de `card`."""
    title_match = _TITLE_RE.search(index_html)
    if title_match is None:
        raise ValueError("La página no tiene la etiqueta <title>")
    head_match = _HEAD_END_RE.search(index_html)
    if head_match is None:
        raise ValueError("La página no tiene </head>")

    page_title = (
        "La Redacción"
        if card.kind == "website"
        else f"{card.title} — La Redacción"
    )
    markup = (
        index_html[: title_match.start()]
        + f"<title>{_escape(page_title)}</title>"
        + index_html[title_match.end() :]
    )
    head_match = _HEAD_END_RE.search(markup)
    metadata = _meta_tags(card)
    markup = (
        markup[: head_match.start()]
        + f"  {metadata}\n"
        + markup[head_match.start() :]
    )
    return _absolute_attributes(markup)
