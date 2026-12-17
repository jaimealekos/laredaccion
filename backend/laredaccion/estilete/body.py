"""Extracción del cuerpo de una noticia en bloques ordenados."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import lxml.etree
import lxml.html
import trafilatura

from .config import ExtractConfig
from .metadata import LiveUpdate
from .textnorm import clean_text, compare_key

BlockKind = Literal["parrafo", "ladillo", "item"]
Method = Literal["anclado_dom", "anclado_trafilatura", "cuerpo_jsonld", "trafilatura"]

_REMOVED_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "iframe",
        "form",
        "button",
        "select",
        "nav",
        "footer",
        "aside",
        "figcaption",
        "figure",
    }
)
_DOM_TAGS = frozenset({"p", "h2", "h3", "h4", "li", "blockquote", "div"})
_BLOCK_DESCENDANTS = frozenset(
    {
        "p",
        "div",
        "ul",
        "ol",
        "li",
        "table",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "section",
        "article",
    }
)
_SENTENCE_SPLIT = re.compile(r'(?<=[.!?…»"”])\s+(?=[«"“¿¡A-ZÁÉÍÓÚÑÜ0-9])')
_SECTION_SEPARATORS = re.compile(r"\s+[-|·•]\s+")
_TAIL_ENDINGS = (".", ":", ";", "?", "!", "»", '"')
_LIVE_TIME = re.compile(r"^(\d{1,2})[:.](\d{2})(?:\s*h(?:oras)?\.?)?")


@dataclass(frozen=True)
class Block:
    kind: BlockKind
    text: str


@dataclass(frozen=True)
class BodyResult:
    blocks: tuple[Block, ...]
    method: Method
    coverage: float | None
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class LiveSplit:
    intro: tuple[Block, ...]
    updates: tuple[LiveUpdate, ...]


def extract_blocks(html: str, body_text: str | None, cfg: ExtractConfig) -> BodyResult:
    """Devuelve los bloques del cuerpo, anclados al texto de referencia cuando lo hay."""
    junk = tuple(re.compile(pattern, re.IGNORECASE) for pattern in cfg.junk_patterns)

    if body_text is None or len(body_text) < cfg.min_article_chars:
        blocks = _trim_tail(
            _filter_junk(_trafilatura_blocks(html, None, cfg, anchored=False), junk)
        )
        warnings = () if blocks else ("sin_cuerpo",)
        return BodyResult(blocks=blocks, method="trafilatura", coverage=None, warnings=warnings)

    ref = compare_key(body_text)
    dom = _dom_blocks(html, ref, cfg)
    trafilatura_blocks = _trafilatura_blocks(html, ref, cfg, anchored=True)
    dom_coverage = _coverage(dom, ref)
    trafilatura_coverage = _coverage(trafilatura_blocks, ref)

    if trafilatura_coverage > dom_coverage:
        blocks, coverage, method = trafilatura_blocks, trafilatura_coverage, "anclado_trafilatura"
    else:
        blocks, coverage, method = dom, dom_coverage, "anclado_dom"

    if coverage < cfg.min_coverage:
        return _infer_blocks(body_text, cfg)

    return BodyResult(
        blocks=_trim_tail(_filter_junk(blocks, junk), items=False),
        method=method,
        coverage=coverage,
        warnings=(),
    )


def _tag(element: lxml.etree._Element) -> str:
    return element.tag.lower() if isinstance(element.tag, str) else ""


def _block_text(element: lxml.etree._Element) -> str:
    return clean_text(element.text_content()).replace("\n", " ")


def _valid_heading(text: str, cfg: ExtractConfig) -> bool:
    words = len(text.split())
    return cfg.min_heading_words <= words <= cfg.max_heading_words


def _anchored(text: str, ref: str, cfg: ExtractConfig) -> bool:
    return len(clean_text(text)) >= cfg.min_paragraph_chars and compare_key(text) in ref


def _coverage(blocks: tuple[Block, ...], ref: str) -> float:
    if not ref:
        return 0.0
    keys = {compare_key(block.text) for block in blocks if block.kind in ("parrafo", "item")}
    return min(1.0, sum(len(key) for key in keys) / len(ref))


def _filter_junk(blocks: tuple[Block, ...], junk: tuple[re.Pattern[str], ...]) -> tuple[Block, ...]:
    return tuple(block for block in blocks if not any(pattern.match(block.text) for pattern in junk))


def _is_section_list(text: str) -> bool:
    stripped = text.strip()
    if stripped.endswith(_TAIL_ENDINGS):
        return False
    pieces = _SECTION_SEPARATORS.split(stripped)
    return len(pieces) >= 4 and all(len(piece.split()) <= 4 for piece in pieces)


def _keeps_paragraph(blocks: list[Block], dropped: int) -> bool:
    return any(block.kind == "parrafo" for block in blocks[:-dropped])


def _trailing_items(blocks: list[Block]) -> list[Block]:
    index = len(blocks)
    while index > 0 and blocks[index - 1].kind == "item":
        index -= 1
    return blocks[index:]


def _trim_tail(blocks: tuple[Block, ...], items: bool = True) -> tuple[Block, ...]:
    """Quita basura al final: listas de secciones y, sin referencia, enlaces sueltos.

    Un cuerpo anclado solo pierde listas de secciones (algunos medios las meten en
    articleBody); sus `item` finales son parte de la noticia.
    """
    trimmed = list(blocks)
    while trimmed:
        if _is_section_list(trimmed[-1].text):
            if not _keeps_paragraph(trimmed, 1):
                break
            trimmed.pop()
            continue
        trailing = _trailing_items(trimmed) if items else []
        if trailing and all(not block.text.strip().endswith(_TAIL_ENDINGS) for block in trailing):
            if not _keeps_paragraph(trimmed, len(trailing)):
                break
            del trimmed[-len(trailing) :]
            continue
        break
    if len(trimmed) < len(blocks):
        while trimmed and trimmed[-1].kind == "ladillo":
            trimmed.pop()
    return tuple(trimmed)


def infer_live(blocks: tuple[Block, ...], min_updates: int) -> LiveSplit | None:
    """Separa la introducción de un directo y sus entradas con hora, si hay suficientes."""
    intro: list[Block] = []
    entries: list[tuple[str, list[str]]] = []
    index = 0
    while index < len(blocks):
        parsed = _live_time(blocks[index].text)
        if parsed is None:
            if entries:
                if blocks[index].text.strip():
                    entries[-1][1].append(blocks[index].text)
            else:
                intro.append(blocks[index])
            index += 1
            continue

        published, rest = parsed
        if rest:
            entries.append((published, [rest]))
        else:
            index += 1
            following = blocks[index].text if index < len(blocks) else ""
            if _live_time(following) is not None:
                entries.append((published, []))
                continue
            entries.append((published, [following] if following.strip() else []))
        index += 1

    if len(entries) < min_updates or not _newest_first(entries):
        return None
    updates = tuple(
        LiveUpdate(published=published, headline=None, text="\n".join(parts))
        for published, parts in entries
    )
    return LiveSplit(intro=tuple(intro), updates=updates)


def _newest_first(entries: list[tuple[str, list[str]]]) -> bool:
    """Un directo pone primero lo último; una cronología dentro de una noticia va en orden."""
    times = [published for published, _ in entries]
    descending = sum(1 for earlier, later in zip(times, times[1:]) if later < earlier)
    return len(times) < 2 or descending * 2 > len(times) - 1


def _live_time(text: str) -> tuple[str, str] | None:
    """Devuelve la hora normalizada y el texto restante si el bloque empieza por una hora."""
    match = _LIVE_TIME.match(text)
    if match is None:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    rest = text[match.end() :]
    if rest and not (rest[0].isspace() or rest[0].isupper() or not rest[0].isalnum()):
        return None
    return f"{hour:02d}:{minute:02d}", rest.strip()


def _drop_unwanted(root: lxml.html.HtmlElement) -> None:
    for element in list(root.iter()):
        if element is root or _tag(element) not in _REMOVED_TAGS:
            continue
        if element.getparent() is not None:
            element.drop_tree()


def _has_block_descendant(element: lxml.etree._Element) -> bool:
    return any(_tag(descendant) in _BLOCK_DESCENDANTS for descendant in element.iterdescendants())


def _dom_blocks(html: str, ref: str, cfg: ExtractConfig) -> tuple[Block, ...]:
    try:
        root = lxml.html.fromstring(html)
    except (lxml.etree.LxmlError, ValueError):
        return ()
    if _tag(root) in _REMOVED_TAGS:
        return ()

    _drop_unwanted(root)
    entries: list[tuple[str, Block | str]] = []
    seen: set[str] = set()
    _walk_dom(root, ref, cfg, entries, seen)
    return _finalize(entries)


def _walk_dom(
    element: lxml.etree._Element,
    ref: str,
    cfg: ExtractConfig,
    entries: list[tuple[str, Block | str]],
    seen: set[str],
) -> None:
    tag = _tag(element)
    candidate = tag in _DOM_TAGS and (tag != "div" or not _has_block_descendant(element))
    if candidate:
        text = _block_text(element)
        if tag in ("p", "li", "blockquote", "div"):
            if _anchored(text, ref, cfg):
                key = compare_key(text)
                if key not in seen:
                    seen.add(key)
                    kind: BlockKind = "item" if tag == "li" else "parrafo"
                    entries.append(("block", Block(kind=kind, text=text)))
                    return
        elif tag in ("h2", "h3", "h4") and _valid_heading(text, cfg):
            entries.append(("heading", text))
            return

    for child in element:
        if isinstance(child.tag, str):
            _walk_dom(child, ref, cfg, entries, seen)


def _finalize(entries: list[tuple[str, Block | str]]) -> tuple[Block, ...]:
    collapsed: list[tuple[str, Block | str]] = []
    index = 0
    while index < len(entries):
        if entries[index][0] != "heading":
            collapsed.append(entries[index])
            index += 1
            continue
        end = index
        while end < len(entries) and entries[end][0] == "heading":
            end += 1
        collapsed.append(entries[end - 1])
        index = end

    blocks: list[Block] = []
    for position, (kind, payload) in enumerate(collapsed):
        if kind == "heading":
            before = any(
                name == "block" and isinstance(value, Block) and value.kind == "parrafo"
                for name, value in collapsed[:position]
            )
            after = any(
                name == "block" and isinstance(value, Block) and value.kind == "parrafo"
                for name, value in collapsed[position + 1 :]
            )
            if before and after:
                blocks.append(Block(kind="ladillo", text=str(payload)))
        else:
            blocks.append(payload)  # type: ignore[arg-type]
    return tuple(blocks)


def _trafilatura_blocks(
    html: str, ref: str | None, cfg: ExtractConfig, *, anchored: bool
) -> tuple[Block, ...]:
    try:
        xml = trafilatura.extract(
            html,
            output_format="xml",
            favor_precision=True,
            include_comments=False,
            include_tables=False,
            include_images=False,
            include_links=False,
        )
    except (ValueError, lxml.etree.LxmlError):
        return ()
    if xml is None:
        return ()

    try:
        document = lxml.etree.fromstring(xml)
    except lxml.etree.LxmlError:
        return ()

    mains = document.findall(".//main")
    if _tag(document) == "main":
        container = document
    elif mains:
        container = mains[0]
    else:
        container = document

    entries: list[tuple[str, Block | str]] = []
    seen: set[str] = set()
    taken: set[lxml.etree._Element] = set()
    for element in container.iterdescendants():
        if any(ancestor in taken for ancestor in element.iterancestors()):
            continue
        tag = _tag(element)
        if tag not in ("p", "quote", "head", "item"):
            continue
        text = clean_text("".join(element.itertext())).replace("\n", " ")
        if not text:
            continue
        if tag == "head":
            if _valid_heading(text, cfg):
                entries.append(("heading", text))
                taken.add(element)
            continue

        if anchored:
            key = compare_key(text)
            accepted = _anchored(text, ref or "", cfg) and key not in seen
        else:
            key = compare_key(text)
            duplicate = key in seen
            if tag in ("p", "quote"):
                accepted = len(text) >= cfg.min_paragraph_chars and not duplicate
            else:
                accepted = not duplicate

        if not accepted:
            continue
        seen.add(key)
        taken.add(element)
        kind: BlockKind = "item" if tag == "item" else "parrafo"
        entries.append(("block", Block(kind=kind, text=text)))

    return _finalize(entries)


def _infer_blocks(body_text: str, cfg: ExtractConfig) -> BodyResult:
    if "\n" in body_text:
        lines = (clean_text(line) for line in body_text.splitlines())
        blocks = tuple(Block(kind="parrafo", text=line) for line in lines if line)
        return BodyResult(blocks=blocks, method="cuerpo_jsonld", coverage=1.0, warnings=())

    sentences = [sentence.strip() for sentence in _SENTENCE_SPLIT.split(body_text)]
    sentences = [sentence for sentence in sentences if sentence]
    size = cfg.sentences_per_paragraph
    blocks = []
    for start in range(0, len(sentences), size):
        text = clean_text(" ".join(sentences[start : start + size])).replace("\n", " ")
        if text:
            blocks.append(Block(kind="parrafo", text=text))
    return BodyResult(
        blocks=tuple(blocks),
        method="cuerpo_jsonld",
        coverage=1.0,
        warnings=("parrafos_inferidos",),
    )
