"""Descarga y normalización de titulares de una fuente.

Lee el RSS y, si procede, la portada HTML, y devuelve los titulares con la
posición que ocupan en la portada.
"""

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timezone
from html import unescape
from typing import NamedTuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import feedparser
import httpx
from bs4 import BeautifulSoup, NavigableString

from laredaccion import netguard, proxy
from laredaccion.models import FetchOutcome, RawItem, SourceRow

_LOGGER = logging.getLogger(__name__)

BROWSER_UA: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

ACCEPT_LANGUAGE = "es-ES,es;q=0.9"
SUMMARY_MAX_LEN = 500

TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "ref",
        "int",
        "ns_campaign",
        "ns_mchannel",
        "ns_source",
        "ns_linkname",
        "ns_fee",
        "mc_cid",
        "mc_eid",
    }
)
HEADING_TAGS = ("h1", "h2", "h3", "h4")
# Antetítulo de portada («Vídeo», «Opina», «Campaña.»): elemento propio y corto
# al principio del encabezado. Medido en las portadas del 26/11: El Debate,
# Vozpópuli y El Plural los usan (130 casos, ninguno era parte del titular).
KICKER_MAX_WORDS = 6
KICKER_MAX_CHARS = 45
_KICKER_SEPARATORS = " /|·-–—:"
# Negrita o cursiva al principio es énfasis del titular, no antetítulo
# (20minutos: «<b>Anticorrupción pide interrogar</b> a Santos Cerdán…»).
_EMPHASIS_TAGS = frozenset({"b", "strong", "em", "i", "mark"})
_AUTHOR_TYPES = frozenset(
    {
        "NewsArticle",
        "Article",
        "ReportageNewsArticle",
        "OpinionNewsArticle",
        "AnalysisNewsArticle",
        "LiveBlogPosting",
    }
)
_MAX_AUTHORS = 3
_EMAIL_NAME_RE = re.compile(r"^[^()]*@[^()]*\(([^()]+)\)$")
_META_IMAGES = (
    ("property", "og:image"),
    ("property", "og:image:secure_url"),
    ("name", "twitter:image"),
    ("name", "twitter:image:src"),
)


class PageMeta(NamedTuple):
    """Firma e imagen que declara la propia página del artículo."""

    author: str | None
    image: str | None
    via_proxy: bool = False
    proxy_error: str | None = None


class _RouteResult(NamedTuple):
    """Resultado de una descarga que puede pasar por el proxy."""

    response: httpx.Response | None
    reason: str | None
    via_proxy: bool = False
    direct_ok: bool = False
    direct_blocked: bool = False
    proxy_error: str | None = None


def _collapsed(text: str) -> str:
    """Colapsa los espacios en blanco de un texto ya sin etiquetas."""
    return " ".join(text.split())


def _clean_text(value: str | None) -> str:
    """Quita HTML y colapsa espacios; devuelve cadena vacía si no hay texto."""
    if not value:
        return ""
    if "<" in value:
        text = BeautifulSoup(value, "lxml").get_text(" ", strip=True)
    else:
        text = unescape(value)
    return _collapsed(text)


def _is_tracking_param(name: str) -> bool:
    key = name.lower()
    return key.startswith("utm_") or key in TRACKING_PARAMS


def canonical_url(url: str) -> str:
    """Devuelve la URL canónica: https, host en minúsculas y sin seguimiento."""
    parsed = urlsplit(url)
    netloc = parsed.netloc.lower()

    pairs = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not _is_tracking_param(key)
    ]
    query = urlencode(sorted(pairs))

    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"

    return urlunsplit(("https", netloc, path, query, ""))


def _entry_section(entry) -> str | None:
    for tag in entry.get("tags") or []:
        term = (tag.get("term") or "").strip()
        if term:
            return term
    return None


def _entry_image(entry, base_url: str) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        for media in entry.get(key) or []:
            url = (media.get("url") or "").strip()
            media_type = (media.get("type") or "").lower()
            medium = (media.get("medium") or "").lower()
            if url and (media_type.startswith("image") or medium == "image"):
                image = normalize_image(url, base_url)
                if image is not None:
                    return image

    for enclosure in entry.get("enclosures") or []:
        href = (enclosure.get("href") or "").strip()
        enclosure_type = (enclosure.get("type") or "").lower()
        if href and enclosure_type.startswith("image"):
            image = normalize_image(href, base_url)
            if image is not None:
                return image
    return None


def _entry_published(entry) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime(*parsed[:6], tzinfo=timezone.utc)


def _author_names(value: str) -> list[str]:
    """Normaliza un valor de autoría en uno o varios nombres."""
    text = _clean_text(value)
    if not text:
        return []
    match = _EMAIL_NAME_RE.match(text)
    if match is not None:
        text = _collapsed(match.group(1))
    return [
        name
        for name in (_clean_text(part) for part in text.split(","))
        if name
    ]


def _join_authors(names: Sequence[str], limit: int | None = None) -> str | None:
    """Une nombres sin repetir, con coma y espacio, hasta el límite."""
    unique: list[str] = []
    for name in names:
        if name and name not in unique:
            unique.append(name)
        if limit is not None and len(unique) >= limit:
            break
    return ", ".join(unique) if unique else None


def _entry_author(entry) -> str | None:
    """Firma del RSS: `dc:creator`/<author> o, en Atom, `author/name`."""
    raw: list[str] = []
    for author in entry.get("authors") or []:
        if isinstance(author, dict) and author.get("name"):
            raw.append(str(author["name"]))
        elif isinstance(author, str):
            raw.append(author)
    if not raw and entry.get("author"):
        raw.append(str(entry["author"]))

    names: list[str] = []
    for value in raw:
        names.extend(_author_names(value))
    return _join_authors(names)


def parse_rss(xml: bytes, source_id: str) -> list[RawItem]:
    """Convierte un RSS 2.0 o Atom en titulares normalizados."""
    feed = feedparser.parse(xml)
    items: list[RawItem] = []

    for entry in feed.entries:
        link = (entry.get("link") or "").strip()
        title = _clean_text(entry.get("title"))
        if not link or not title:
            continue

        try:
            url = canonical_url(link)
        except ValueError:
            continue

        summary = _clean_text(entry.get("summary"))[:SUMMARY_MAX_LEN]
        items.append(
            RawItem(
                source_id=source_id,
                url=url,
                title=title,
                summary=summary or None,
                section=_entry_section(entry),
                image=_entry_image(entry, url),
                published_at=_entry_published(entry),
                position=None,
                heading_level=None,
                author=_entry_author(entry),
                origin="rss",
            )
        )

    return items


def _iso_datetime(value: object) -> datetime | None:
    """Convierte una fecha ISO de JSON (con o sin zona) a datetime UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _wp_section(url: str) -> str | None:
    """Sección de un artículo de WordPress según la primera parte de su ruta."""
    parts = [part for part in urlsplit(url).path.split("/") if part]
    if not parts:
        return None
    return parts[0]


def parse_wp_posts(raw: bytes, source_id: str) -> list[RawItem]:
    """Convierte la respuesta de `/wp-json/wp/v2/posts` en titulares."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"JSON de WordPress inválido: {exc}") from None
    if not isinstance(data, list):
        raise ValueError("La respuesta de WordPress no es una lista de artículos")
    items: list[RawItem] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        raw_title = entry.get("title")
        if isinstance(raw_title, dict):
            raw_title = raw_title.get("rendered")
        title = _clean_text(raw_title if isinstance(raw_title, str) else "")
        link = entry.get("link")
        if not isinstance(link, str) or not link.strip() or not title:
            continue
        try:
            url = canonical_url(link.strip())
        except ValueError:
            continue
        raw_excerpt = entry.get("excerpt")
        if isinstance(raw_excerpt, dict):
            raw_excerpt = raw_excerpt.get("rendered")
        summary = _clean_text(
            raw_excerpt if isinstance(raw_excerpt, str) else ""
        )[:SUMMARY_MAX_LEN]
        items.append(
            RawItem(
                source_id=source_id,
                url=url,
                title=title,
                summary=summary or None,
                section=_wp_section(url),
                image=None,
                published_at=_iso_datetime(
                    entry.get("date_gmt") or entry.get("date")
                ),
                position=None,
                heading_level=None,
                author=None,
                origin="wp_json",
            )
        )
    return items


def registered_domain(host: str) -> str:
    """Devuelve los dos últimos segmentos del host."""
    segments = [segment for segment in host.rstrip(".").split(".") if segment]
    if len(segments) < 2:
        return host.lower()
    return ".".join(segments[-2:]).lower()


def _candidate(element, allow_parent=False):
    """Enlace del candidato: él mismo, uno interior o, si se pide, su antepasado."""
    if element.name == "a":
        return element if element.has_attr("href") else None
    link = element.find("a", href=True)
    if link is None and allow_parent:
        link = element.find_parent("a", href=True)
    return link


def _element_text(element) -> str:
    return _collapsed(element.get_text(" ", strip=True))


def split_kicker(element) -> tuple[str | None, str]:
    """Separa el antetítulo del titular de un encabezado de portada.

    Antetítulo = el primer texto del encabezado, si va en un elemento propio
    (no es texto suelto del encabezado ni el enlace entero), tiene como mucho
    KICKER_MAX_WORDS palabras y KICKER_MAX_CHARS caracteres y deja detrás un
    titular. Devuelve (antetítulo o None, titular sin él).
    """
    full = _element_text(element)
    first = next(
        (node for node in element.descendants
         if isinstance(node, NavigableString) and node.strip()),
        None,
    )
    if first is None or first.parent is element:
        return None, full
    holder = first.parent
    # Sube mientras el padre no añada texto: el antetítulo es el bloque entero.
    while (
        holder.parent is not element
        and _element_text(holder.parent) == _element_text(holder)
    ):
        holder = holder.parent
    kicker = _element_text(holder)
    if (
        holder.name in _EMPHASIS_TAGS
        or kicker == full
        or len(kicker) > KICKER_MAX_CHARS
        or len(kicker.split()) > KICKER_MAX_WORDS
        or not full.startswith(kicker)
    ):
        return None, full
    title = full[len(kicker):].lstrip(_KICKER_SEPARATORS)
    # Resto en minúscula: el «antetítulo» era el arranque del propio titular.
    if not title or title[0].islower():
        return None, full
    return kicker.rstrip(_KICKER_SEPARATORS + "."), title


def parse_home(
    html: bytes,
    base_url: str,
    source_id: str,
    selector: str | None,
    min_title_len: int,
) -> list[RawItem]:
    """Extrae los titulares de la portada HTML con su posición y nivel."""
    soup = BeautifulSoup(html, "lxml")
    base_host = (urlsplit(base_url).hostname or "").lower()
    base_domain = registered_domain(base_host)
    base_canonical = canonical_url(base_url)

    if selector:
        candidates = [
            (split_kicker(element)[1], _candidate(element), None)
            for element in soup.select(selector)
        ]
    else:
        candidates = [
            (
                split_kicker(heading)[1],
                _candidate(heading, allow_parent=True),
                int(heading.name[1]),
            )
            for heading in soup.find_all(HEADING_TAGS)
        ]

    items: list[RawItem] = []
    seen: set[str] = set()

    for title, link, heading_level in candidates:
        if link is None or len(title) < min_title_len:
            continue

        href = (link.get("href") or "").strip()
        if not href:
            continue

        resolved = urljoin(base_url, href)
        host = (urlsplit(resolved).hostname or "").lower()
        if not host or registered_domain(host) != base_domain:
            continue

        url = canonical_url(resolved)
        if url == base_canonical or url in seen:
            continue

        seen.add(url)
        items.append(
            RawItem(
                source_id=source_id,
                url=url,
                title=title,
                summary=None,
                section=None,
                image=None,
                published_at=None,
                position=len(items),
                heading_level=heading_level,
                origin="home",
            )
        )

    return items


def merge_items(home: Sequence[RawItem], rss: Sequence[RawItem]) -> list[RawItem]:
    """Une por URL: portada primero y datos de RSS para las URLs comunes."""
    rss_by_url = {item.url: item for item in rss}
    merged: list[RawItem] = []
    seen: set[str] = set()

    for item in home:
        if item.url in seen:
            continue
        rss_item = rss_by_url.get(item.url)
        if rss_item is not None:
            item = replace(
                item,
                summary=rss_item.summary,
                section=rss_item.section,
                image=rss_item.image,
                published_at=rss_item.published_at,
                author=rss_item.author,
            )
        merged.append(item)
        seen.add(item.url)

    for item in rss:
        if item.url in seen:
            continue
        merged.append(item)
        seen.add(item.url)

    return merged


class ArticlePage(NamedTuple):
    """HTML de un artículo para extraer su texto, sin levantar excepciones."""

    html: str | None
    error: str | None
    via_proxy: bool = False
    proxy_error: str | None = None


def fetch_article_html(
    client: netguard.SafeClient,
    url: str,
    plan: proxy.ProxyPlan | None = None,
) -> ArticlePage:
    """Descarga el HTML de un artículo aplicando el modo de proxy del medio."""
    result = _routed_fetch(client, url, plan)
    if result.response is None:
        return ArticlePage(
            None,
            result.reason or "sin respuesta",
            result.via_proxy or result.proxy_error is not None,
            result.proxy_error,
        )
    try:
        html = result.response.text
    except Exception as exc:
        return ArticlePage(
            None, _failure_reason(exc), result.via_proxy, result.proxy_error
        )
    return ArticlePage(html, None, result.via_proxy, result.proxy_error)


def fetch_page_meta(
    client: netguard.SafeClient,
    url: str,
    plan: proxy.ProxyPlan | None = None,
) -> PageMeta:
    """Descarga la página del artículo y devuelve su firma e imagen.

    No lanza por red ni por HTML: si no hay un dato, deja el motivo en el log.
    Con `plan`, la página sigue el modo de proxy de su medio.
    """
    result = _routed_fetch(client, url, plan)
    if result.response is None:
        _LOGGER.warning(
            "No se pudo leer la página de %s: %s", url, result.reason
        )
        return PageMeta(
            None,
            None,
            result.via_proxy or result.proxy_error is not None,
            result.proxy_error,
        )
    response = result.response
    try:
        soup = BeautifulSoup(response.content, "lxml")
        author = _join_authors(_html_authors(soup), _MAX_AUTHORS)
        image = _html_image(soup, url)
    except Exception as exc:
        _LOGGER.warning(
            "No se pudieron extraer firma e imagen de %s: %s",
            url,
            _failure_reason(exc),
        )
        return PageMeta(None, None, result.via_proxy)
    if author is None:
        _LOGGER.info("Sin firma en %s", url)
    if image is None:
        _LOGGER.info("Sin imagen en %s", url)
    return PageMeta(author, image, result.via_proxy)


def _html_authors(soup) -> list[str]:
    names = _json_ld_authors(soup)
    return names if names else _meta_authors(soup)


def _html_image(soup, base_url: str) -> str | None:
    for attribute, expected in _META_IMAGES:
        for meta in soup.find_all("meta", attrs={attribute: expected}):
            image = normalize_image(meta.get("content"), base_url)
            if image is not None:
                return image

    image = _json_ld_image(soup, base_url)
    if image is not None:
        return image

    for link in soup.find_all("link", rel="image_src"):
        image = normalize_image(link.get("href"), base_url)
        if image is not None:
            return image
    return None


def normalize_image(value, base_url: str) -> str | None:
    """Convierte un valor de imagen en URL absoluta http/https válida."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or candidate.lower().startswith("data:"):
        return None
    try:
        resolved = urljoin(base_url, candidate)
        scheme = urlsplit(resolved).scheme.lower()
    except ValueError:
        return None
    return resolved if scheme in ("http", "https") else None


def _json_ld_payloads(soup):
    """Carga los bloques JSON-LD válidos de la página, en orden de documento."""
    for script in soup.find_all("script"):
        script_type = (script.get("type") or "").strip().lower()
        if script_type != "application/ld+json":
            continue
        try:
            yield json.loads(script.get_text())
        except (TypeError, ValueError) as exc:
            _LOGGER.debug("JSON-LD inválido: %s", exc)


def _json_ld_authors(soup) -> list[str]:
    for payload in _json_ld_payloads(soup):
        names = _json_ld_author_from(payload)
        if names:
            return names
    return []


def _json_ld_image(soup, base_url: str) -> str | None:
    for payload in _json_ld_payloads(soup):
        for node in _json_nodes(payload):
            if not _is_article_node(node):
                continue
            image = _image_from_json_value(node.get("image"), base_url)
            if image is not None:
                return image
    return None


def _image_from_json_value(value, base_url: str) -> str | None:
    if isinstance(value, str):
        return normalize_image(value, base_url)
    if isinstance(value, dict):
        for key in ("url", "contentUrl"):
            image = normalize_image(value.get(key), base_url)
            if image is not None:
                return image
        return None
    if isinstance(value, list):
        for child in value:
            image = _image_from_json_value(child, base_url)
            if image is not None:
                return image
    return None


def _is_article_node(node: dict) -> bool:
    node_type = node.get("@type")
    types = node_type if isinstance(node_type, list) else [node_type]
    return any(item in _AUTHOR_TYPES for item in types)


def _json_ld_author_from(payload) -> list[str]:
    nodes = list(_json_nodes(payload))
    index: dict[str, dict] = {}
    for node in nodes:
        reference = node.get("@id")
        if not isinstance(reference, str):
            continue
        previous = index.get(reference)
        if previous is None or (
            "name" not in previous and "name" in node
        ):
            index[reference] = node
    for node in nodes:
        if not _is_article_node(node):
            continue
        names = _author_value_names(node.get("author"), index)
        if names:
            return names
    return []


def _json_nodes(value):
    """Recorre objetos y listas JSON en orden de documento."""
    if isinstance(value, dict):
        yield value
        graph = value.get("@graph")
        if graph is not None:
            yield from _json_nodes(graph)
        for key, child in value.items():
            if key != "@graph" and isinstance(child, (dict, list)):
                yield from _json_nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _json_nodes(child)


def _author_value_names(
    value, index: dict | None = None, seen: set[int] | None = None
) -> list[str]:
    index = index or {}
    seen = seen or set()
    names: list[str] = []
    if isinstance(value, str):
        names.extend(_author_names(value))
    elif isinstance(value, dict):
        name = value.get("name")
        if isinstance(name, str):
            names.extend(_author_names(name))
        else:
            reference = index.get(value.get("@id"))
            if reference is not None and id(reference) not in seen:
                seen.add(id(reference))
                names.extend(_author_value_names(reference, index, seen))
    elif isinstance(value, list):
        for child in value:
            names.extend(_author_value_names(child, index, seen))
    return names


def _meta_authors(soup) -> list[str]:
    candidates = (
        ("name", "author"),
        ("property", "article:author"),
    )
    for attribute, expected in candidates:
        for meta in soup.find_all("meta", attrs={attribute: expected}):
            value = (meta.get("content") or "").strip()
            if not value or _looks_like_url(value):
                continue
            names = _author_names(value)
            if names:
                return names
    return []


def _looks_like_url(value: str) -> bool:
    parsed = urlsplit(value)
    return (
        parsed.scheme in ("http", "https")
        or value.startswith("//")
        or value.lower().startswith("www.")
    )


def _fetch(
    client: netguard.SafeClient, url: str
) -> tuple[httpx.Response | None, str | None]:
    """Descarga una URL; devuelve la respuesta o el motivo del fallo."""
    try:
        response = client.get(
            url,
            headers={
                "User-Agent": BROWSER_UA,
                "Accept-Language": ACCEPT_LANGUAGE,
            },
            follow_redirects=True,
        )
    except netguard.FetchError as exc:
        return None, str(exc) or type(exc).__name__
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        return None, reason

    if response.status_code != 200:
        return None, f"HTTP {response.status_code}"
    return response, None


def _routed_fetch(
    client: netguard.SafeClient,
    url: str,
    plan: proxy.ProxyPlan | None,
) -> _RouteResult:
    """Descarga una URL aplicando el modo de proxy del medio."""
    mode = plan.mode if plan is not None else "direct"
    if mode == "always":
        if plan is None or plan.proxy_client is None:
            return _RouteResult(None, proxy.PROXY_REQUIRED_ERROR)
        response, reason = _fetch(plan.proxy_client, url)
        return _RouteResult(
            response,
            reason,
            via_proxy=True,
            proxy_error=reason if response is None else None,
        )

    if mode == "auto" and plan is not None and plan.stick:
        response, reason = _fetch(plan.proxy_client, url)
        return _RouteResult(
            response,
            reason,
            via_proxy=True,
            proxy_error=reason if response is None else None,
        )

    response, reason = _fetch(client, url)
    if response is not None:
        return _RouteResult(response, None, direct_ok=True)

    blocked = proxy.is_blocking_or_network(reason)
    if (
        mode == "auto"
        and plan is not None
        and plan.proxy_client is not None
        and blocked
    ):
        proxy_response, proxy_reason = _fetch(plan.proxy_client, url)
        if proxy_response is not None:
            return _RouteResult(
                proxy_response,
                f"directo: {reason}; por proxy",
                via_proxy=True,
                direct_blocked=True,
            )
        return _RouteResult(
            None,
            f"{reason}; por proxy: {proxy_reason}",
            direct_blocked=True,
            proxy_error=proxy_reason,
        )
    return _RouteResult(None, reason, direct_blocked=blocked)


def _failure_reason(exc: Exception) -> str:
    message = str(exc)
    return message if message else type(exc).__name__


def _warning(url: str, reason: str | None) -> str:
    """Aviso de una vía fallida; el error de «siempre por proxy» va sin URL."""
    if reason == proxy.PROXY_REQUIRED_ERROR:
        return reason
    return f"{url}: {reason}"


def fetch_source(
    source: SourceRow,
    client: netguard.SafeClient,
    min_title_len: int,
    plan: proxy.ProxyPlan | None = None,
) -> FetchOutcome:
    """Descarga las vías de una fuente y combina sus titulares."""
    warnings: list[str] = []
    rss_items: list[RawItem] = []
    wp_items: list[RawItem] = []
    home_items: list[RawItem] = []
    via_proxy = False
    direct_ok = False
    direct_blocked = False

    def fetch(url: str) -> _RouteResult:
        nonlocal via_proxy, direct_ok, direct_blocked
        result = _routed_fetch(client, url, plan)
        via_proxy = via_proxy or result.via_proxy
        direct_ok = direct_ok or result.direct_ok
        direct_blocked = direct_blocked or result.direct_blocked
        return result

    for url in source.rss_urls:
        result = fetch(url)
        if result.response is None:
            warnings.append(_warning(url, result.reason))
            continue
        if result.reason:
            warnings.append(result.reason)
        try:
            rss_items.extend(parse_rss(result.response.content, source.id))
        except Exception as exc:
            warnings.append(f"{url}: {_failure_reason(exc)}")

    for url in getattr(source, "wp_json_urls", ()):
        result = fetch(url)
        if result.response is None:
            warnings.append(_warning(url, result.reason))
            continue
        if result.reason:
            warnings.append(result.reason)
        try:
            wp_items.extend(parse_wp_posts(result.response.content, source.id))
        except Exception as exc:
            warnings.append(f"{url}: {_failure_reason(exc)}")

    if source.scrape_home:
        result = fetch(source.home_url)
        if result.response is None:
            warnings.append(_warning(source.home_url, result.reason))
        else:
            if result.reason:
                warnings.append(result.reason)
            try:
                home_items = parse_home(
                    result.response.content,
                    source.home_url,
                    source.id,
                    source.selector,
                    min_title_len,
                )
            except Exception as exc:
                warnings.append(f"{source.home_url}: {_failure_reason(exc)}")

    feed_items = list(rss_items)
    seen_urls = {item.url for item in feed_items}
    for item in wp_items:
        if item.url not in seen_urls:
            feed_items.append(item)
            seen_urls.add(item.url)
    items = merge_items(home_items, feed_items)
    if items:
        return FetchOutcome(
            ok=True,
            error="; ".join(warnings) if warnings else None,
            items=tuple(items),
            via_proxy=via_proxy,
            direct_ok=direct_ok,
            direct_blocked=direct_blocked,
        )

    return FetchOutcome(
        ok=False,
        error="; ".join(warnings) if warnings else "Sin titulares",
        items=(),
        via_proxy=via_proxy,
        direct_ok=direct_ok,
        direct_blocked=direct_blocked,
    )
