"""Descubrimiento automático de cómo leer un medio, sin IA.

Dada la dirección de una portada, deduce el nombre, un id libre, sus RSS y si
hace falta leer la portada HTML. Solo usa HTTP y `fetcher`.
"""

import re
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from . import fetcher, netguard, proxy
from .models import Discovery

# Ajustes del descubrimiento, no configurables por el usuario: son cotas para
# no encadenar decenas de descargas ni aceptar feeds casi vacíos.
DISCOVERY_MAX_FEEDS = 12
DISCOVERY_MIN_ITEMS = 5
DISCOVERY_MIN_HOME_ITEMS = 8
DISCOVERY_MAX_SAMPLE = 8
# Mismo valor por defecto que `Settings.min_title_len` en config.py.
DISCOVERY_MIN_TITLE_LEN = 25

_COMMON_FEEDS = (
    "/rss",
    "/rss/",
    "/feed",
    "/feed/",
    "/rss.xml",
    "/feed.xml",
    "/index.xml",
    "/rss/home.xml",
    "/rss/portada.xml",
    "/?outputType=xml",
)
_TITLE_SEPARATORS = re.compile(r"\s+[|–—-]\s+")
# Si los encabezados h1-h4 no dan titulares, se prueban estos selectores (en
# orden) y se guarda el primero que llegue al mínimo. Visto el 03/12: El Salto
# pone los titulares en <h5 class="card-title">.
_FALLBACK_SELECTORS = (
    "h1, h2, h3, h4, h5, h6",
    "article a",
)
_ID_STRIP = re.compile(r"[^a-z0-9]")


class DiscoveryError(Exception):
    """No se pudo deducir una forma de leer el medio.

    `retryable` indica que la portada falló por bloqueo o red, así que tiene
    sentido repetir el descubrimiento por el proxy.
    """

    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


def discover(
    client: netguard.SafeClient, url: str, existing_ids: set[str]
) -> Discovery:
    """Descubre la definición de la fuente que hay detrás de `url`."""
    requested = _with_scheme(url)
    response, reason = fetcher._fetch(client, requested)
    if response is None:
        if reason is not None and reason.startswith(netguard.BLOCKED_PREFIX):
            raise DiscoveryError("Esa dirección no está permitida")
        raise DiscoveryError(
            "No se pudo leer esa dirección",
            retryable=proxy.is_blocking_or_network(reason),
        )

    html = response.content
    encoding = response.charset_encoding
    final_url = str(response.url)
    parsed = urlsplit(final_url)
    # La portada conserva su ruta (bbc.com/mundo); los RSS habituales se
    # buscan desde la raíz del sitio.
    site_root = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    home_url = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", "")
    )
    host = parsed.hostname or ""
    domain = fetcher.registered_domain(host)
    soup = BeautifulSoup(html, "lxml", from_encoding=encoding)

    base_id = _base_id(host)
    name = _clean_name(
        _site_name(soup) or _title_name(soup) or _host_name(host), base_id
    )
    source_id = _free_id(base_id, existing_ids)

    selector, home_items = _read_home(html, home_url, source_id, encoding)
    home_urls = {item.url for item in home_items}
    scrape_home = len(home_items) >= DISCOVERY_MIN_HOME_ITEMS

    best_url, best_items, best_score = _best_feed(
        client, soup, final_url, site_root, domain, home_urls
    )
    if best_url is None and not scrape_home:
        raise DiscoveryError(
            f"No se han encontrado titulares en {home_url}: ni RSS ni portada legible"
        )

    rss_items = len(best_items)
    sample_source = home_items if scrape_home else best_items
    return Discovery(
        id=source_id,
        name=name,
        home_url=home_url,
        rss_urls=(best_url,) if best_url is not None else (),
        scrape_home=scrape_home,
        selector=selector if scrape_home else None,
        home_items=len(home_items),
        rss_items=rss_items,
        sample=tuple(item.title for item in sample_source[:DISCOVERY_MAX_SAMPLE]),
        notes=_notes(best_url, best_score, rss_items, len(home_items), scrape_home),
    )


def _read_home(
    html: bytes, home_url: str, source_id: str, encoding: str | None
) -> tuple[str | None, list]:
    """Titulares de la portada: con h1-h4 y, si no bastan, con un selector de reserva."""
    items = fetcher.parse_home(
        html, home_url, source_id, None, DISCOVERY_MIN_TITLE_LEN, encoding
    )
    if len(items) >= DISCOVERY_MIN_HOME_ITEMS:
        return None, items
    for selector in _FALLBACK_SELECTORS:
        found = fetcher.parse_home(
            html, home_url, source_id, selector, DISCOVERY_MIN_TITLE_LEN, encoding
        )
        if len(found) >= DISCOVERY_MIN_HOME_ITEMS:
            return selector, found
    return None, items


def _clean_name(name: str, base_id: str) -> str:
    """Quita del nombre el resto del <title> y el «www.» («www.20minutos.es -
    Últimas Noticias» → «20minutos»): se queda con el trozo que contiene el id."""
    parts = [part.strip() for part in _TITLE_SEPARATORS.split(name) if part.strip()]
    if len(parts) > 1:
        matching = [p for p in parts if base_id and base_id in _ID_STRIP.sub("", p.lower())]
        name = matching[0] if matching else min(parts, key=len)
    if " " not in name and "." in name:
        name = _host_name(name).rsplit(".", 1)[0]
    return name


def _with_scheme(url: str) -> str:
    """Añade https:// si la dirección no trae esquema."""
    value = url.strip()
    if not urlsplit(value).scheme:
        value = "https://" + value
    return value


def _site_name(soup) -> str | None:
    for attribute, key in (
        ("property", "og:site_name"),
        ("name", "application-name"),
    ):
        for meta in soup.find_all("meta", attrs={attribute: key}):
            value = (meta.get("content") or "").strip()
            if value:
                return value
    return None


def _title_name(soup) -> str | None:
    title = soup.find("title")
    if title is None:
        return None
    # Entero: `_clean_name` elige el trozo con el nombre del medio.
    return title.get_text(" ", strip=True) or None


def _host_name(host: str) -> str:
    value = host.rstrip(".").lower()
    return value[4:] if value.startswith("www.") else value


def _base_id(host: str) -> str:
    """Host sin www ni dominio de primer nivel, solo letras y números."""
    labels = [label for label in host.rstrip(".").lower().split(".") if label]
    if labels and labels[0] == "www":
        labels = labels[1:]
    if len(labels) > 1:
        labels = labels[:-1]
    return _ID_STRIP.sub("", "".join(labels)) or "fuente"


def _free_id(base: str, existing_ids: set[str]) -> str:
    candidate = base
    suffix = 2
    while candidate in existing_ids:
        candidate = f"{base}{suffix}"
        suffix += 1
    return candidate


def _feed_candidates(soup, base_url: str, home_url: str) -> list[str]:
    """RSS declarados en la portada y rutas habituales, en orden y sin repetir."""
    candidates: list[str] = []
    for link in soup.find_all("link", rel="alternate"):
        link_type = (link.get("type") or "").lower()
        href = (link.get("href") or "").strip()
        if href and ("rss" in link_type or "atom" in link_type):
            candidates.append(urljoin(base_url, href))
    candidates.extend(home_url + path for path in _COMMON_FEEDS)

    unique: list[str] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique[:DISCOVERY_MAX_FEEDS]


def _best_feed(
    client: netguard.SafeClient,
    soup,
    base_url: str,
    home_url: str,
    domain: str,
    home_urls: set[str],
) -> tuple[str | None, list, int]:
    """Prueba los feeds y devuelve el que más enlaces tiene en la portada."""
    best_url: str | None = None
    best_items: list = []
    best_score = -1

    for candidate in _feed_candidates(soup, base_url, home_url):
        response, _ = fetcher._fetch(client, candidate)
        if response is None:
            continue
        items = fetcher.parse_rss(response.content, "discovery")
        same_domain = [
            item
            for item in items
            if fetcher.registered_domain(
                urlsplit(item.url).hostname or ""
            )
            == domain
        ]
        if len(same_domain) < DISCOVERY_MIN_ITEMS:
            continue
        score = len({item.url for item in same_domain} & home_urls)
        if score > best_score:
            best_url = candidate
            best_items = same_domain
            best_score = score

    return best_url, best_items, best_score


def _notes(
    rss_url: str | None,
    score: int,
    rss_items: int,
    home_items: int,
    scrape_home: bool,
) -> tuple[str, ...]:
    if rss_url is None:
        return ("Sin RSS: solo portada", f"Portada: {home_items} titulares")

    notes = [f"RSS: {rss_url} ({rss_items} artículos, {score} en portada)"]
    if scrape_home:
        notes.append(f"Portada: {home_items} titulares")
    else:
        notes.append("Sin portada: solo RSS")
    return tuple(notes)
