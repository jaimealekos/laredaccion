"""Lectura de los datos estructurados de una página de noticia."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

from lxml import html as lxml_html
from lxml.etree import ParserError

from .textnorm import clean_text, compare_key

Kind = Literal["noticia", "directo", "desconocido"]

_ARTICLE_TYPES = frozenset(
    {
        "NewsArticle",
        "Article",
        "ReportageNewsArticle",
        "AnalysisNewsArticle",
        "OpinionNewsArticle",
        "BackgroundNewsArticle",
        "ReviewNewsArticle",
        "BlogPosting",
        "LiveBlogPosting",
        "Report",
    }
)
_LIVE_TYPE = "LiveBlogPosting"
_JSONLD_WARNING = "jsonld_invalido"
# Separadores que pueden unir el titular con el nombre del medio.
_TITLE_SUFFIX = re.compile(r"\s+[|\-–—]\s+")
# Marcas con las que algunos CMS señalan un titular cortado.
_TRUNCATION_MARKS = ("u...", "…", "...")
_WORD = re.compile(r"\w+")
# Aviso cuando el tipo de pieza sale de la estructura del HTML y no de una declaración.
_INFERRED_KIND_WARNING = "tipo_inferido"
_ELLIPSIS_MARKS = ("…", "...")


@dataclass(frozen=True)
class LiveUpdate:
    published: str | None
    headline: str | None
    text: str


@dataclass(frozen=True)
class Metadata:
    kind: Kind
    headline: str | None
    standfirst: str | None
    body_text: str | None
    published: str | None
    modified: str | None
    authors: tuple[str, ...]
    publisher: str | None
    section: str | None
    language: str | None
    accessible_for_free: bool | None
    live_updates: tuple[LiveUpdate, ...]
    warnings: tuple[str, ...]


def read_metadata(html: str) -> Metadata:
    """Devuelve los metadatos de la página; nunca lanza por su contenido."""
    root = _parse(html)
    if root is None:
        return _empty_metadata()

    nodes, warnings = _read_jsonld(root)
    article_nodes = [node for node in nodes if _is_article(node)]
    live_nodes = [node for node in nodes if _is_live(node)]
    main = _main_node(article_nodes)

    publisher = _publisher_name(main.get("publisher")) if main else None
    if publisher is None:
        publisher = _meta(root, "og:site_name")

    og_title = _meta(root, "og:title")
    h1_text = _element_text(root, "h1")
    headline = _first_text(
        _clean(main.get("headline")) if main else None,
        og_title,
        _meta(root, "twitter:title"),
        h1_text,
        _element_text(root, "title"),
    )
    headline = _complete_truncated_headline(headline, og_title, h1_text)
    headline = _strip_publisher_suffix(headline, publisher)

    body_text = _clean(main.get("articleBody")) if main else None
    kind = _kind(article_nodes, live_nodes, root)
    if kind == "desconocido" and _single_article_with_h1(root):
        kind = "noticia"
        warnings = (*warnings, _INFERRED_KIND_WARNING)

    return Metadata(
        kind=kind,
        headline=headline,
        standfirst=_standfirst(root, main, headline, body_text),
        body_text=body_text,
        published=_first_text(
            _clean(main.get("datePublished")) if main else None,
            _meta(root, "article:published_time"),
        ),
        modified=_first_text(
            _clean(main.get("dateModified")) if main else None,
            _meta(root, "article:modified_time"),
        ),
        authors=_authors(root, main),
        publisher=publisher,
        section=_first_text(
            _section(main) if main else None,
            _meta(root, "article:section"),
        ),
        language=_first_text(
            _language(main) if main else None,
            _clean(root.get("lang")),
        ),
        accessible_for_free=_accessible_for_free(main),
        live_updates=_live_updates(live_nodes),
        warnings=warnings,
    )


def _parse(html: str) -> lxml_html.HtmlElement | None:
    try:
        return lxml_html.fromstring(html)
    except (ParserError, ValueError):
        return None


def _empty_metadata() -> Metadata:
    return Metadata(
        kind="desconocido",
        headline=None,
        standfirst=None,
        body_text=None,
        published=None,
        modified=None,
        authors=(),
        publisher=None,
        section=None,
        language=None,
        accessible_for_free=None,
        live_updates=(),
        warnings=(),
    )


def _read_jsonld(root: lxml_html.HtmlElement) -> tuple[list[dict[str, object]], tuple[str, ...]]:
    nodes: list[dict[str, object]] = []
    invalid = False
    for script in root.xpath("//script"):
        script_type = (script.get("type") or "").strip().casefold()
        if script_type != "application/ld+json":
            continue
        try:
            data = json.loads(script.text or "", strict=False)
            parsed_nodes = list(_iter_nodes(data))
        except (ValueError, RecursionError):
            invalid = True
            continue
        nodes.extend(parsed_nodes)
    warnings = (_JSONLD_WARNING,) if invalid else ()
    return nodes, warnings


def _iter_nodes(value: object):
    if isinstance(value, list):
        for item in value:
            yield from _iter_nodes(item)
        return
    if isinstance(value, dict):
        yield value
        if "@graph" in value:
            yield from _iter_nodes(value["@graph"])


def _types(node: dict[str, object]) -> tuple[str, ...]:
    raw = node.get("@type")
    if isinstance(raw, str):
        return (raw,)
    if isinstance(raw, list):
        return tuple(item for item in raw if isinstance(item, str))
    return ()


def _is_article(node: dict[str, object]) -> bool:
    return any(node_type in _ARTICLE_TYPES for node_type in _types(node))


def _is_live(node: dict[str, object]) -> bool:
    return _LIVE_TYPE in _types(node)


def _main_node(article_nodes: list[dict[str, object]]) -> dict[str, object] | None:
    if not article_nodes:
        return None
    lengths = [len(_clean(node.get("articleBody")) or "") for node in article_nodes]
    longest = max(lengths)
    candidates = [
        node for node, length in zip(article_nodes, lengths) if length == longest
    ]
    if longest == 0:
        candidates = article_nodes
    for node in candidates:
        if not _is_live(node):
            return node
    return candidates[0]


def _clean(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = clean_text(value)
    return cleaned or None


def _first_text(*values: str | None) -> str | None:
    for value in values:
        if value:
            return value
    return None


def _meta(root: lxml_html.HtmlElement, key: str) -> str | None:
    wanted = key.casefold()
    for element in root.xpath("//meta"):
        prop = (element.get("property") or "").casefold()
        name = (element.get("name") or "").casefold()
        if prop != wanted and name != wanted:
            continue
        content = _clean(element.get("content"))
        if content is not None:
            return content
    return None


def _element_text(root: lxml_html.HtmlElement, tag: str) -> str | None:
    elements = root.xpath(f"//{tag}")
    if not elements:
        return None
    return _clean(elements[0].text_content())


def _strip_publisher_suffix(headline: str | None, publisher: str | None) -> str | None:
    if not headline or not publisher:
        return headline
    for match in _TITLE_SUFFIX.finditer(headline):
        suffix = headline[match.end() :]
        if compare_key(suffix) == compare_key(publisher):
            return headline[: match.start()].strip() or None
    return headline


def _remove_trailing_ellipsis(text: str) -> str:
    for mark in _ELLIPSIS_MARKS:
        if text.endswith(mark):
            return text[: -len(mark)].rstrip()
    return text


def _remove_truncation_mark(text: str) -> str:
    for mark in _TRUNCATION_MARKS:
        if text.endswith(mark):
            return text[: -len(mark)].rstrip()
    return text


def _cut_mid_word(headline: str, candidate: str) -> bool:
    """Sin marca de corte, un titular solo cuenta como cortado si acaba a mitad de palabra."""
    head_words = [compare_key(word) for word in _WORD.findall(headline)]
    candidate_words = [compare_key(word) for word in _WORD.findall(candidate)]
    count = len(head_words)
    if count == 0 or len(candidate_words) < count:
        return False
    last, whole = head_words[-1], candidate_words[count - 1]
    same_start = head_words[:-1] == candidate_words[: count - 1]
    return same_start and whole != last and whole.startswith(last)


def _complete_truncated_headline(
    headline: str | None,
    og_title: str | None,
    h1_text: str | None,
) -> str | None:
    """Sustituye un titular cortado por el candidato más largo que lo completa."""
    if not headline:
        return headline
    trimmed = _remove_truncation_mark(headline)
    marked = trimmed != headline
    base_key = compare_key(trimmed)
    if not base_key:
        return headline
    best: str | None = None
    best_length = len(base_key)
    for candidate in (og_title, h1_text):
        if not candidate:
            continue
        candidate_key = compare_key(candidate)
        if not candidate_key.startswith(base_key) or len(candidate_key) <= best_length:
            continue
        if marked or _cut_mid_word(trimmed, candidate):
            best = candidate
            best_length = len(candidate_key)
    return best if best is not None else headline


def _standfirst(
    root: lxml_html.HtmlElement,
    main: dict[str, object] | None,
    headline: str | None,
    body_text: str | None,
) -> str | None:
    candidates = (
        _clean(main.get("description")) if main else None,
        _meta(root, "og:description"),
        _meta(root, "description"),
    )
    headline_key = compare_key(headline) if headline else None
    body_key = compare_key(body_text) if body_text else None
    for candidate in candidates:
        if not candidate:
            continue
        key = compare_key(candidate)
        if not key:
            continue
        if headline_key is not None and key == headline_key:
            continue
        if body_key:
            body_start_key = compare_key(_remove_trailing_ellipsis(candidate))
            # El prefijo se comprueba aparte porque así lo pide el contrato literal,
            # aunque la ventana siguiente ya lo cubriría.
            if body_key.startswith(body_start_key) or body_start_key in body_key[
                : len(body_start_key) + 200
            ]:
                continue
        return candidate
    return None


def _publisher_name(value: object) -> str | None:
    if isinstance(value, str):
        return _clean(value)
    if isinstance(value, dict):
        return _clean(value.get("name"))
    if isinstance(value, list):
        for item in value:
            name = _publisher_name(item)
            if name is not None:
                return name
    return None


def _author_names(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        name = _clean(value)
        return (name,) if name else ()
    if isinstance(value, dict):
        name = _clean(value.get("name"))
        return (name,) if name else ()
    if isinstance(value, list):
        names: list[str] = []
        for item in value:
            names.extend(_author_names(item))
        return tuple(names)
    return ()


def _authors(root: lxml_html.HtmlElement, main: dict[str, object] | None) -> tuple[str, ...]:
    names = _author_names(main.get("author")) if main else ()
    if not names:
        meta_author = _meta(root, "author")
        names = (meta_author,) if meta_author else ()
    unique: list[str] = []
    seen: set[str] = set()
    for name in names:
        key = compare_key(name)
        if key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return tuple(unique)


def _section(main: dict[str, object]) -> str | None:
    raw = main.get("articleSection")
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    return _clean(raw)


def _language(main: dict[str, object]) -> str | None:
    raw = main.get("inLanguage")
    if isinstance(raw, dict):
        raw = raw.get("name")
    return _clean(raw)


def _accessible_for_free(main: dict[str, object] | None) -> bool | None:
    if main is None or "isAccessibleForFree" not in main:
        return None
    value = main["isAccessibleForFree"]
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().casefold()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    return None


def _live_updates(live_nodes: list[dict[str, object]]) -> tuple[LiveUpdate, ...]:
    updates: list[LiveUpdate] = []
    for node in live_nodes:
        raw = node.get("liveBlogUpdate")
        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            if not isinstance(item, dict):
                continue
            text = _clean(item.get("articleBody")) or _clean(item.get("text"))
            if not text:
                continue
            updates.append(
                LiveUpdate(
                    published=_clean(item.get("datePublished")),
                    headline=_clean(item.get("headline")),
                    text=text,
                )
            )
    return tuple(updates)


def _single_article_with_h1(root: lxml_html.HtmlElement) -> bool:
    """Último recurso (Berria): un único <article> con el <h1> dentro y sin declaración de tipo."""
    articles = root.findall(".//article")
    return len(articles) == 1 and articles[0].find(".//h1") is not None


def _kind(
    article_nodes: list[dict[str, object]],
    live_nodes: list[dict[str, object]],
    root: lxml_html.HtmlElement,
) -> Kind:
    if live_nodes:
        return "directo"
    if article_nodes:
        return "noticia"
    og_type = _meta(root, "og:type")
    if og_type is not None and og_type.casefold() == "article":
        return "noticia"
    return "desconocido"
