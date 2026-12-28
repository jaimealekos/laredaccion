"""Conversión de una página HTML en un artículo o en un error explícito."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from urllib.parse import urlsplit

from .body import Block, Method, extract_blocks, infer_live
from .config import ExtractConfig
from .metadata import LiveUpdate, read_metadata
from .textnorm import compare_key

Kind = Literal["noticia", "directo"]
_ELLIPSIS_MARKS = ("…", "...")
_CONTINUE_READING = "continuar leyendo"
_LEGAL_SUFFIX = re.compile(
    r"(?:^|[\s,])(?:S\.L\.U\.|S\.L\.|S\.A\.U\.|S\.A\.|SLU|SAU|SL|SA)\.?\s*$",
    re.IGNORECASE,
)
_EDITOR_PREFIXES = ("Ediciones ", "Editorial ", "Grupo ")


@dataclass(frozen=True)
class Article:
    url: str
    medium: str
    kind: Kind
    headline: str
    standfirst: str | None
    blocks: tuple[Block, ...]
    published: str | None
    modified: str | None
    authors: tuple[str, ...]
    section: str | None
    language: str | None
    accessible_for_free: bool | None
    live_updates: tuple[LiveUpdate, ...]
    method: Method
    coverage: float | None
    warnings: tuple[str, ...]

    def to_dict(self) -> dict:
        """Devuelve el artículo como un diccionario serializable con JSON."""
        return {
            "url": self.url,
            "medium": self.medium,
            "kind": self.kind,
            "headline": self.headline,
            "standfirst": self.standfirst,
            "blocks": [{"kind": block.kind, "text": block.text} for block in self.blocks],
            "published": self.published,
            "modified": self.modified,
            "authors": list(self.authors),
            "section": self.section,
            "language": self.language,
            "accessible_for_free": self.accessible_for_free,
            "live_updates": [
                {
                    "published": update.published,
                    "headline": update.headline,
                    "text": update.text,
                }
                for update in self.live_updates
            ],
            "method": self.method,
            "coverage": self.coverage,
            "warnings": list(self.warnings),
        }


_ARTICLE_KEYS = (
    "url",
    "medium",
    "kind",
    "headline",
    "standfirst",
    "blocks",
    "published",
    "modified",
    "authors",
    "section",
    "language",
    "accessible_for_free",
    "live_updates",
    "method",
    "coverage",
    "warnings",
)


def article_from_dict(data: dict) -> Article:
    """Reconstruye el artículo desde el diccionario de `Article.to_dict()`."""
    for key in _ARTICLE_KEYS:
        if key not in data:
            raise ValueError(f"falta la clave obligatoria '{key}' en el artículo")
    return Article(
        url=data["url"],
        medium=data["medium"],
        kind=data["kind"],
        headline=data["headline"],
        standfirst=data["standfirst"],
        blocks=tuple(_block_from_dict(item) for item in data["blocks"]),
        published=data["published"],
        modified=data["modified"],
        authors=tuple(data["authors"]),
        section=data["section"],
        language=data["language"],
        accessible_for_free=data["accessible_for_free"],
        live_updates=tuple(_update_from_dict(item) for item in data["live_updates"]),
        method=data["method"],
        coverage=data["coverage"],
        warnings=tuple(data["warnings"]),
    )


def _block_from_dict(data: dict) -> Block:
    if not isinstance(data, dict):
        raise ValueError("cada bloque del artículo debe ser un diccionario")
    return Block(kind=_required_key(data, "kind"), text=_required_key(data, "text"))


def _update_from_dict(data: dict) -> LiveUpdate:
    return LiveUpdate(
        published=_required_key(data, "published"),
        headline=_required_key(data, "headline"),
        text=_required_key(data, "text"),
    )


def _required_key(data: dict, key: str) -> object:
    if key not in data:
        raise ValueError(f"falta la clave obligatoria '{key}' en el artículo")
    return data[key]


class NotAnArticle(Exception):
    """La página no contiene una noticia que se pueda extraer."""

    def __init__(self, message: str, url: str) -> None:
        super().__init__(message)
        self.url = url


def extract_html(
    html: str,
    url: str,
    cfg: ExtractConfig | None = None,
    medium: str | None = None,
) -> Article:
    """Extrae el artículo de una página HTML ya descargada."""
    config = ExtractConfig() if cfg is None else cfg
    meta = read_metadata(html)
    body = extract_blocks(html, meta.body_text, config)

    blocks = _drop_repeated_blocks(body.blocks, meta.headline, meta.standfirst)
    standfirst = _real_standfirst(meta.standfirst, blocks)
    chars = sum(
        len(block.text) for block in blocks if block.kind in ("parrafo", "item")
    )

    kind, blocks, live_updates, inferred_live = _live_split(
        meta.kind, blocks, meta.live_updates, config.min_live_updates
    )

    if meta.kind == "desconocido":
        raise NotAnArticle(
            f"{url} no parece una noticia: no declara ser un artículo "
            "(ni JSON-LD de artículo ni og:type=article)",
            url,
        )
    if (
        kind == "noticia"
        and chars < config.min_article_chars
        and not live_updates
    ):
        if meta.accessible_for_free is False or "muro_de_pago" in meta.warnings:
            raise NotAnArticle(
                f"{url}: muro de pago o cuerpo insuficiente ({chars} caracteres)",
                url,
            )
        raise NotAnArticle(
            f"{url}: solo se han encontrado {chars} caracteres de cuerpo; "
            "puede ser una portada, una galería o una noticia tras muro de pago",
            url,
        )
    if not meta.headline:
        raise NotAnArticle(f"{url}: no se ha encontrado titular", url)

    extra_warnings = ("directo_inferido",) if inferred_live else ()
    warnings = _warnings(
        meta.warnings, body.warnings + extra_warnings, meta.accessible_for_free
    )
    return Article(
        url=url,
        medium=_medium(url, meta.publisher, medium),
        kind=kind,
        headline=meta.headline,
        standfirst=standfirst,
        blocks=blocks,
        published=meta.published,
        modified=meta.modified,
        authors=meta.authors,
        section=meta.section,
        language=meta.language,
        accessible_for_free=meta.accessible_for_free,
        live_updates=live_updates,
        method=body.method,
        coverage=body.coverage,
        warnings=warnings,
    )

def _drop_repeated_blocks(
    blocks: tuple[Block, ...], headline: str | None, standfirst: str | None
) -> tuple[Block, ...]:
    repeated = {compare_key(text) for text in (headline, standfirst) if text} - {""}
    if not repeated:
        return blocks
    return tuple(block for block in blocks if compare_key(block.text) not in repeated)


def _real_standfirst(standfirst: str | None, blocks: tuple[Block, ...]) -> str | None:
    """Descarta una entradilla que solo copia el arranque de los primeros bloques."""
    if not standfirst:
        return standfirst
    key = _body_start_key(standfirst)
    joined_key = compare_key("".join(block.text for block in blocks[:2]))
    if key and joined_key.startswith(key):
        return None
    return standfirst


def _live_split(
    kind: str,
    blocks: tuple[Block, ...],
    live_updates: tuple[LiveUpdate, ...],
    min_updates: int,
) -> tuple[str, tuple[Block, ...], tuple[LiveUpdate, ...], bool]:
    """Convierte en directo una noticia cuyo cuerpo es una sucesión de entradas con hora."""
    if kind != "noticia" or live_updates:
        return kind, blocks, live_updates, False
    split = infer_live(blocks, min_updates)
    if split is None:
        return kind, blocks, live_updates, False
    return "directo", split.intro, split.updates, True


def _body_start_key(text: str) -> str:
    matches = list(re.finditer(re.escape(_CONTINUE_READING), text, re.IGNORECASE))
    if matches:
        text = text[: matches[-1].start()]
    cleaned = text.rstrip()
    for mark in _ELLIPSIS_MARKS:
        if cleaned.endswith(mark):
            cleaned = cleaned[: -len(mark)].rstrip()
            break
    return compare_key(cleaned)


def _warnings(
    meta_warnings: tuple[str, ...], body_warnings: tuple[str, ...], accessible: bool | None
) -> tuple[str, ...]:
    all_warnings = meta_warnings + body_warnings
    if accessible is False:
        all_warnings += ("muro_de_pago",)
    unique: list[str] = []
    seen: set[str] = set()
    for warning in all_warnings:
        if warning not in seen:
            seen.add(warning)
            unique.append(warning)
    return tuple(unique)


def _medium(url: str, publisher: str | None, source_name: str | None) -> str:
    if source_name:
        return source_name
    return _publisher_name(publisher) or (urlsplit(url).hostname or url)


def _publisher_name(publisher: str | None) -> str | None:
    """Quita la forma jurídica y los prefijos editoriales del nombre del medio."""
    if not publisher:
        return None
    name = _LEGAL_SUFFIX.sub("", publisher).strip(" ,")
    stripped = True
    while stripped:
        stripped = False
        for prefix in _EDITOR_PREFIXES:
            if name.casefold().startswith(prefix.casefold()):
                name = name[len(prefix) :].strip()
                stripped = True
                break
    return name or None
