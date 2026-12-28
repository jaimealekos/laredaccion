"""Tipos de datos compartidos por todo el backend.

Solo dataclasses inmutables y dos utilidades para serializar vectores.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np

TZ = ZoneInfo("Europe/Madrid")

TOPICS: tuple[str, ...] = (
    "politica_nacional",
    "politica_internacional",
    "economia",
    "sociedad",
    "sucesos",
    "tribunales",
    "madrid",
    "cultura",
    "ciencia",
    "tecnologia",
    "salud",
    "educacion",
    "medio_ambiente",
    "deportes",
    "gente",
    "opinion",
    "otros",
)
KINDS: tuple[str, ...] = (
    "ultima_hora",
    "noticia",
    "analisis",
    "opinion",
    "entrevista",
    "servicio",
    "deportes",
    "otros",
)
SCOPES: tuple[str, ...] = ("madrid", "espana", "internacional")
CATEGORIES: tuple[str, ...] = ("general", "deportes")

# Línea ideológica de un medio, en el orden en que se presentan.
IDEOLOGIES: dict[str, str] = {
    "izquierda": "Izquierda",
    "centroizquierda": "Centroizquierda",
    "centro": "Centro",
    "centroderecha": "Centroderecha",
    "derecha": "Derecha",
}
UNASSIGNED_IDEOLOGY_LABEL = "Sin asignar"

# Nombres legibles para la web y las explicaciones.
TOPIC_LABELS: dict[str, str] = {
    "politica_nacional": "Política nacional",
    "politica_internacional": "Política internacional",
    "economia": "Economía",
    "sociedad": "Sociedad",
    "sucesos": "Sucesos",
    "tribunales": "Tribunales",
    "madrid": "Madrid",
    "cultura": "Cultura",
    "ciencia": "Ciencia",
    "tecnologia": "Tecnología",
    "salud": "Salud",
    "educacion": "Educación",
    "medio_ambiente": "Medio ambiente",
    "deportes": "Deportes",
    "gente": "Gente",
    "opinion": "Opinión",
    "otros": "Otros",
}
KIND_LABELS: dict[str, str] = {
    "ultima_hora": "Última hora",
    "noticia": "Noticia",
    "analisis": "Análisis",
    "opinion": "Opinión",
    "entrevista": "Entrevista",
    "servicio": "Servicio",
    "deportes": "Deportes",
    "otros": "Otros",
}
SCOPE_LABELS: dict[str, str] = {
    "madrid": "Madrid",
    "espana": "España",
    "internacional": "Internacional",
}


def sort_key(name: str) -> str:
    """Clave de orden alfabético: sin tildes y sin distinguir mayúsculas."""
    decomposed = unicodedata.normalize("NFKD", name)
    plain = "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character)
    )
    return plain.casefold()


@dataclass(frozen=True)
class SourceDef:
    """Definición de una fuente tal como aparece en config/sources.yaml."""

    id: str
    name: str
    category: str
    home_url: str
    rss_urls: tuple[str, ...]
    scrape_home: bool
    selector: str | None
    wp_json_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceRow:
    """Fuente en base de datos: definición más estado editable."""

    id: str
    name: str
    category: str
    home_url: str
    rss_urls: tuple[str, ...]
    scrape_home: bool
    selector: str | None
    enabled: bool
    cadence_min: int | None
    origin: str = "config"
    removed: bool = False
    proxy_mode: str = "auto"
    ideology: str | None = None
    wp_json_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class Discovery:
    """Definición de una fuente deducida de su portada, sin IA."""

    id: str
    name: str
    home_url: str
    rss_urls: tuple[str, ...]
    scrape_home: bool
    selector: str | None
    home_items: int
    rss_items: int
    sample: tuple[str, ...]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class RawItem:
    """Titular recién leído, aún sin guardar."""

    source_id: str
    url: str
    title: str
    summary: str | None
    section: str | None
    image: str | None
    published_at: datetime | None
    position: int | None
    heading_level: int | None
    author: str | None = None
    # Vía por la que llegó el titular: "home" (portada HTML) o "rss".
    origin: str = "rss"


@dataclass(frozen=True)
class FetchOutcome:
    """Resultado de leer una fuente."""

    ok: bool
    error: str | None
    items: tuple[RawItem, ...]
    via_proxy: bool = False
    direct_ok: bool = False
    direct_blocked: bool = False
    latency_ms: int | None = None


@dataclass(frozen=True)
class Article:
    """Artículo almacenado y, si procede, ya enriquecido."""

    id: int
    source_id: str
    url: str
    title: str
    summary: str | None
    section: str | None
    image: str | None
    published_at: datetime | None
    first_seen: datetime
    last_seen: datetime
    topic: str | None
    subtopic: str | None
    entities: tuple[str, ...]
    kind: str | None
    scope: str | None
    embedding: np.ndarray | None
    story_id: int | None
    author: str | None = None
    image_credit: str | None = None


@dataclass(frozen=True)
class Enrichment:
    """Resultado de etiquetar un artículo."""

    article_id: int
    topic: str
    subtopic: str | None
    entities: tuple[str, ...]
    kind: str
    scope: str
    embedding: np.ndarray


@dataclass(frozen=True)
class StoryMember:
    """Artículo reciente de una historia abierta, con su vector."""

    article_id: int
    story_id: int
    title: str
    topic: str | None
    first_seen: datetime
    embedding: np.ndarray


@dataclass(frozen=True)
class StoryRef:
    """Lo mínimo necesario para agrupar artículos en historias."""

    id: int
    title: str
    centroid: np.ndarray
    updated_at: datetime
    topic: str | None = None


@dataclass(frozen=True)
class HeadlineSource:
    """Titular de un medio dentro de una historia, para generar el titular."""

    source_id: str
    source_name: str
    title: str


@dataclass(frozen=True)
class HeadlineCandidate:
    """Historia candidata a titular generado, con su estado y sus titulares."""

    id: int
    n_sources: int
    gen_title: str | None
    gen_title_at: datetime | None
    gen_title_sources: int | None
    gen_title_facts: tuple[str, ...]
    gen_title_tried_at: datetime | None
    sources: tuple[HeadlineSource, ...]


@dataclass(frozen=True)
class Appearance:
    """Posición del artículo en la última recogida correcta de su fuente."""

    article_id: int
    source_id: str
    position: int | None
    heading_level: int | None


@dataclass(frozen=True)
class StoryBundle:
    """Historia con sus artículos y apariencias para la web."""

    id: int
    title: str
    first_seen: datetime
    updated_at: datetime
    articles: tuple[Article, ...]
    appearances: tuple[Appearance, ...]
    source_names: dict[str, str]
    # Hora de cada medio en la historia completa, antes de quitar los medios
    # excluidos por el lector: el orden temporal se calcula sobre todos.
    # `None` = se calcula con `articles`.
    source_times: dict[str, datetime] | None = None
    # Titular generado por IA a partir de los titulares de todos los medios.
    generated_title: str | None = None
    generated_at: datetime | None = None
    # Artículos completos antes de recortar a uno por medio en el feed.
    full_articles: tuple[Article, ...] | None = None
    # Trascendencia pública de la historia (0 a 10) y cuándo se puntuó.
    relevance: float | None = None
    relevance_at: datetime | None = None


def _plain_text(value: str | None) -> str:
    """Minúsculas y sin tildes."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(
        character for character in decomposed if not unicodedata.combining(character)
    ).lower()


_LOTTERY_NAME = re.compile(
    r"\b(?:"
    r"bonoloto|"
    r"(?:la\s+)?primitiva|"
    r"euromillon(?:es)?|"
    r"eurodreams?|"
    r"lototurf|"
    r"quiniela|"
    r"loteria|"
    r"cupon(?:azo)?(?:\s+de\s+la\s+once)?|"
    r"quintuple\s+plus|"
    r"(?:sorteo\s+de\s+)?la\s+once"
    r")\b"
)
_LOTTERY_RESULT = re.compile(
    r"\b(?:"
    r"resultados?|"
    r"numeros\s+(?:premiados|ganadores|agraciados)|"
    r"decimos?\s+premiados?|"
    r"lista\s+de\s+premios|"
    r"premios?\s+del\s+sorteo|"
    r"comprobar|"
    r"comprueba(?:lo)?|"
    r"sorteo\s+(?:de\s+hoy|del\s+dia|de\s+este|de\s+esta)|"
    r"numeros\s+del\s+sorteo"
    r")\b"
)
_DRAW_SEQUENCE = re.compile(r"\b\d{1,2}(?:\s*,\s*\d{1,2}){3,}\b")


_VAGUE_PLACE = re.compile(
    r"\b(?:la|el|esta|dicha|esa|nuestra)\s+"
    r"(?:region|provincia|comunidad|ciudad|localidad|municipio|comarca|zona|pais|territorio)\b"
    r"(?!\s+(?:de|del|vasco|valenciana|foral|autonoma|internacional)\b)"
)
_MATCH_COVERAGE_URL = re.compile(
    r"(?:"
    r"/directo(?:/|\.|$)|-directo(?:\.|/|$)|-en-directo(?:\.|/|$)|en-directo"
    r"|/en-vivo|en-vivo|/cronica/|/cronicas/|/previa/|/resumen(?:/|\.|$)|resumen-"
    r"|/horario|donde-ver|dónde-ver|/alineacion|/onces"
    r"|/apuestas-deportivas|/predicciones|/partidos-en-directo|/como/"
    r"|/segunda/|/segunda-division/|/segunda-federacion/|/primera-federacion/"
    r"|/tercera-federacion/|/preferente/|/regional/|/juvenil/"
    r"|laliga-hypermotion|liga-hypermotion"
    r")"
)
_MATCH_COVERAGE_TITLE = re.compile(
    r"\b(?:en directo|en vivo|resumen|cronica|previa|donde ver|horario|"
    r"cuando juega|a que hora|alineacion|claves tacticas|se miden|"
    r"se enfrentan|recibe a|recibe al|visita a|visita al|juega contra|"
    r"juega hoy|juega este|onces confirmados|segunda division|"
    r"laliga hypermotion|liga hypermotion|segunda federacion|"
    r"primera federacion|tercera federacion)\b"
)
# Palabras sueltas de la dirección: «nba» no puede casar dentro de otra palabra.
_BASKETBALL_URL = re.compile(
    r"(?<![a-z])(?:baloncesto|basket|basketball|basquet|nba|wnba|acb|"
    r"euroliga|euroleague|eurocup|eurobasket|liga-endesa)(?![a-z])"
)
_MATCH_SCORE = re.compile(r"(?<!\d)\d{1,2}\s*[-–—]\s*\d{1,2}(?!\d)")


def vague_place(text: str | None) -> str | None:
    """Expresión geográfica vaga en un titular («la región», «la provincia»…).

    No marca los topónimos completos («la Comunidad de Madrid», «la Región de
    Murcia», «el País Vasco», «la Comunidad Valenciana»). Devuelve el fragmento
    normalizado o `None`.
    """
    match = _VAGUE_PLACE.search(_plain_text(text))
    return match.group(0) if match else None


def is_routine_match_coverage(article: Article) -> bool:
    """¿Es crónica, directo, previa o resumen de un partido o liga menor?

    Se excluye de la Portada general (sigue en Deportes): resultados y previas
    rutinarias, ligas inferiores, servicios de horario/dónde ver. No excluye
    noticias deportivas con entidad propia (fichajes, declaraciones, títulos).
    """
    if article.topic != "deportes":
        return False
    if article.kind == "servicio":
        return True
    url = (article.url or "").casefold()
    title = article.title or ""
    return bool(
        _MATCH_COVERAGE_URL.search(url)
        or _MATCH_COVERAGE_TITLE.search(_plain_text(title))
        or _MATCH_SCORE.search(title)
    )


def is_basketball(article: Article) -> bool:
    """¿Es de baloncesto? Lo dice la dirección: la IA solo etiqueta «deportes»."""
    return bool(_BASKETBALL_URL.search((article.url or "").casefold()))


def is_lottery_result_title(title: str | None) -> bool:
    """¿Es el titular de un resultado automático de sorteo?

    Bonoloto, La Primitiva, Euromillones, Lotería Nacional, Quiniela, Cupón
    de la ONCE... con palabras de resultado/comprobación o la ristra de
    números del sorteo. No incluye noticias sobre loterías (premios, fraudes,
    cambios de normativa) si no son la página de resultados.
    """
    text = _plain_text(title)
    if not text or not _LOTTERY_NAME.search(text):
        return False
    return bool(_LOTTERY_RESULT.search(text) or _DRAW_SEQUENCE.search(text))


_FRONT_PAGE_SUMMARY = re.compile(
    r"^(?:la\s+)?portada\s+(?:del?\s+)?(?:(?:este|esta)\s+)?"
    r"(?:(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo|hoy)\b"
    r"|\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|"
    r"agosto|septiembre|octubre|noviembre|diciembre)\b)"
)


def is_front_page_summary_title(title: str | None) -> bool:
    """¿Es la galería diaria «Portada del domingo 20 de diciembre» de un medio?

    Es la foto de la primera página del periódico, un servicio de la hemeroteca
    del propio medio, no una noticia. Solo casa con el titular de la portada
    fechado (día de la semana o fecha); no con noticias que mencionen portadas.
    """
    text = _plain_text((title or "").strip())
    return bool(text and _FRONT_PAGE_SUMMARY.search(text))


def is_front_page_summary(article: Article) -> bool:
    """¿Es un artículo de la portada diaria del medio (no noticia)?"""
    return is_front_page_summary_title(article.title)


def is_lottery_result(article: Article) -> bool:
    """¿Es un artículo con el resultado de un sorteo (no noticia)?"""
    return is_lottery_result_title(article.title)


def is_opinion(article: Article) -> bool:
    """¿Es un artículo de opinión?

    Lo es si la IA lo etiquetó como tal, si su URL contiene `/opinion/` o si su
    sección empieza por «opini» (sin mayúsculas ni tildes).
    """
    if article.kind == "opinion":
        return True
    if "/opinion/" in article.url:
        return True
    return _plain_text(article.section).startswith("opini")


@dataclass(frozen=True)
class RankedStory:
    """Historia puntuada junto con la explicación de su nota."""

    bundle: StoryBundle
    score: float
    explanation: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class OpinionItem:
    """Artículo de opinión puntuado para la sección «Opinión»."""

    article: Article
    position: int | None
    score: float


@dataclass(frozen=True)
class Digest:
    """Boletín diario generado."""

    id: int
    day: date
    text: str
    created_at: datetime
    detail: list | None = None


@dataclass(frozen=True)
class TextBlock:
    """Bloque de texto extraído de una noticia."""

    kind: str  # parrafo | ladillo | item
    text: str


@dataclass(frozen=True)
class RedaccionStats:
    """Resultado de una pasada de redacción propia."""

    generated: int = 0
    failed: int = 0
    extracted: int = 0


@dataclass(frozen=True)
class ArticleText:
    """Texto completo extraído de un artículo para la redacción."""

    article_id: int
    blocks: tuple[TextBlock, ...]
    text_hash: str
    method: str | None
    warnings: tuple[str, ...]
    extracted_at: datetime
    error: str | None
    headline: str | None = None
    standfirst: str | None = None


@dataclass(frozen=True)
class RedaccionSource:
    """Periódico usado como fuente en una redacción propia."""

    source_id: str
    source_name: str


@dataclass(frozen=True)
class StoryRedaction:
    """Redacción propia de una historia, generada y cacheada una sola vez."""

    story_id: int
    state: str  # pendiente | lista | fallida
    headline: str | None
    standfirst: str | None
    paragraphs: tuple[str, ...]
    model: str | None
    prompt_hash: str
    input_hash: str
    warnings: tuple[str, ...]
    created_at: datetime | None
    updated_at: datetime
    tried_at: datetime | None
    error: str | None
    source_count: int = 0
    lead_source_id: str = ""
    sources: tuple[RedaccionSource, ...] = ()
    turn_text: str | None = None
    turn_at: datetime | None = None


@dataclass(frozen=True)
class UsageRecord:
    """Consumo registrado de una llamada al modelo."""

    ts: datetime
    kind: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    allowance_usd: float
    request_id: str
    provider: str = "opencode_go"


@dataclass(frozen=True)
class AIConfigRow:
    """Configuración del motor de IA guardada desde la web."""

    chat_provider: str
    chat_model: str
    embed_provider: str
    monthly_budget_usd: float | None
    updated_at: datetime


@dataclass(frozen=True)
class UsageSummary:
    """Resumen de consumo de hoy y del mes en curso."""

    today: dict[str, float]
    month: dict[str, float]
    calls_today: int


@dataclass(frozen=True)
class UsageBucket:
    """Consumo agregado de un día, mes, tipo o modelo."""

    key: str
    usd: float
    calls: int
    prompt_tokens: int
    completion_tokens: int


@dataclass(frozen=True)
class UsageProjection:
    """Previsión de gasto del mes en curso por regla de tres."""

    month: str
    spent_usd: float
    since: datetime | None
    elapsed_days: float
    remaining_days: float
    remaining_usd: float
    projected_total_usd: float


@dataclass(frozen=True)
class UsageKindDay:
    """Consumo de un día del mes, desglosado por tipo de llamada."""

    day: str
    by_kind: dict[str, UsageBucket]


@dataclass(frozen=True)
class UsageReport:
    """Consumo de IA para la web, en días y meses de Madrid."""

    generated_at: datetime
    week: tuple[UsageBucket, ...]
    month: tuple[UsageBucket, ...]
    year: tuple[UsageBucket, ...]
    by_kind: tuple[UsageBucket, ...]
    by_model: tuple[UsageBucket, ...]
    by_provider: tuple[UsageBucket, ...]
    projection: UsageProjection
    month_kinds_by_day: tuple[UsageKindDay, ...] = ()
    by_kind_today: tuple[UsageBucket, ...] = ()


@dataclass(frozen=True)
class MeterWindow:
    """Ventana de consumo o límite de un proveedor de IA."""

    key: str
    label: str
    status: str
    percent: float
    resets_at: str | None


@dataclass(frozen=True)
class MeterFigure:
    """Cifra ya formateada que publica un proveedor de IA."""

    label: str
    value: str


@dataclass(frozen=True)
class ProviderMeters:
    """Medidores y cifras de un proveedor para «Consumo IA»."""

    provider: str
    label: str
    checked_at: datetime
    windows: tuple[MeterWindow, ...]
    figures: tuple[MeterFigure, ...]
    error: str | None


@dataclass(frozen=True)
class SourceStatus:
    """Estado editable y de última recogida de una fuente."""

    source_id: str
    name: str
    enabled: bool
    last_attempt: datetime | None
    last_ok: datetime | None
    last_error: str | None
    last_items: int


@dataclass(frozen=True)
class EnrichStats:
    """Contadores de una pasada de etiquetado."""

    tagged: int
    failed: int


@dataclass(frozen=True)
class ClusterStats:
    """Contadores de una pasada de agrupación."""

    new_stories: int
    joined: int
    asked_ai: int
    merged: int = 0
    retired: int = 0


def vec_to_blob(v: np.ndarray) -> bytes:
    """Serializa un vector como float32 little-endian."""
    return np.asarray(v, dtype="<f4").tobytes()


def blob_to_vec(b: bytes) -> np.ndarray:
    """Reconstruye un vector float32 little-endian almacenado como blob."""
    if len(b) % 4 != 0:
        raise ValueError(
            f"Blob de vector con longitud {len(b)} no múltiplo de 4: dato corrupto"
        )
    return np.frombuffer(b, dtype="<f4").copy()


# Instrucciones para qwen3-embedding: sin ellas, titulares sin relación salen con
# coseno 0,7-0,8 y se agrupan; con ellas bajan a ~0,2 (medido el 26/11/2026).
ARTICLE_EMBED_INSTRUCTION = (
    "Instruct: Identifica la noticia concreta de la que habla este titular\nQuery: "
)
