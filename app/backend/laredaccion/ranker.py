"""Puntuación y ordenación de historias para el feed.

Combina la atención de los medios en portada (mejor posición de cada medio,
con caída a partir de las 12 h) y la trascendencia pública de la historia.
Monta además el feed de cada vista a partir de las historias guardadas.
"""

import math
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime, timedelta

import numpy as np

from . import models, storage
from .config import Settings

_SECONDS_PER_HOUR = 3600.0
# Escala de la posición en portada: 1 / (1 + position / 12).
_POSITION_SCALE = 12.0
# Hasta esta edad (en horas) la atención de un artículo no decae.
_NEWS_GRACE_H = 12.0
# Pesos por defecto de RankWeights (editorial 0,6 / frescura 0,4): con su
# cociente se normaliza el cociente real de los pesos que fija la caída.
_DEFAULT_WEIGHT_RATIO = 0.6 / 0.4
# Caída mínima en horas: más frescura pesa hace que la atención envejezca
# antes, pero nunca más deprisa que una vida media de una hora.
_MIN_DECAY_H = 1.0
# Voto de un medio que se lee solo por RSS y no tiene puesto en portada: el
# valor mediano de un artículo cualquiera de portada (0,19 el 26/12/2026).
_UNPLACED_VOTE = 0.2
# Peso de la trascendencia en la nota.
DEFAULT_RELEVANCE_WEIGHT = 0.15
_RELEVANCE_WEIGHT = DEFAULT_RELEVANCE_WEIGHT
# Trascendencia cuando la IA aún no ha puntuado la historia.
_DEFAULT_RELEVANCE = 3.0
# Tope de trascendencia si en las últimas 24 h solo la publica un medio.
_UNCONFIRMED_RELEVANCE_MAX = 5.0
_MAX_EXPLANATION_ITEMS = 5
_DEFAULT_TOPIC = "otros"
_SPORTS_TOPIC = "deportes"
_SPAIN_SHARE = 0.25
_SPAIN_FACTOR = 1.5
_INTERNATIONAL_WINDOW_H = 24
_FRONT_INTERNATIONAL_MIN_SOURCES = 3
_FRONT_INTERNATIONAL_EVERY = 5
_FRONT_SOFT_TOPICS = frozenset(
    {"gente", "cultura", "opinion", "otros"}
)
_SPAIN_WORD_RE = re.compile(r"\bespañ", re.IGNORECASE)
# Noticias de cada portada (la primera, la Segunda y siguientes): las mismas
# que pide la web por página.
FRONT_PAGE_SIZE = 40
# Desde tantos medios, una noticia de baloncesto es de interés general y no
# «deporte menor». Medido el 24/12/2026: el récord de Aday Mara en la NBA, 16;
# la lesión de un jugador de un club, 6 o 7.
_WIDE_BASKETBALL_SOURCES = 10
# Reparto de asuntos parecidos en la Portada: solo se miran las primeras 80
# historias y se cuentan hasta 3 ya recorridas con coseno mayor que 0,72.
_SPREAD_HEAD_SIZE = 80
_SPREAD_SIMILAR_COSINE = 0.72
_SPREAD_MAX_SIMILAR = 3
# Puestos que baja una historia por cada parecida anterior. Entre las
# internacionales cada puesto son cinco de Portada.
_SPREAD_PLACES = 10
_SPREAD_INTERNATIONAL_EVERY = 5

# Memoriza los montajes del feed dentro de una pasada de precalentado.
_FEED_MEMO: ContextVar[
    dict[tuple, list[models.StoryBundle]] | None
] = ContextVar("feed_memo", default=None)


@contextmanager
def feed_memo() -> Iterator[None]:
    """Comparte los montajes de `stories_for_feed` en la pasada actual."""
    token = _FEED_MEMO.set({})
    try:
        yield
    finally:
        _FEED_MEMO.reset(token)


class UnknownView(Exception):
    """Vista de feed desconocida."""


def rank(
    bundles: Sequence[models.StoryBundle],
    settings: Settings,
    now: datetime,
    unplaced_sources: frozenset[str] = frozenset(),
    relevance_weight: float = _RELEVANCE_WEIGHT,
) -> list[models.RankedStory]:
    """Puntúa y ordena las historias; el desempate es la más actualizada.

    `unplaced_sources` son los medios sin puesto en portada (solo RSS): cada
    artículo suyo vale un voto fijo. `relevance_weight` es el peso de la
    trascendencia en la nota.
    """
    ranked = [
        _ranked_story(
            bundle, settings, now, unplaced_sources, relevance_weight
        )
        for bundle in bundles
    ]
    ranked.sort(
        key=lambda story: (story.score, story.bundle.updated_at), reverse=True
    )
    return ranked


def build_feed(
    conn,
    settings: Settings,
    view_key: str,
    now: datetime,
    limit: int,
    offset: int,
    excluded: frozenset[str] = frozenset(),
    with_embeddings: bool = False,
    source_orders: Mapping[str, Sequence[str]] | None = None,
) -> list[models.RankedStory]:
    """Historias de una vista, puntuadas y paginadas.

    Los vectores de los artículos solo se leen con `with_embeddings=True`
    (Opinión los necesita).

    `excluded` son los medios que esa cuenta ha apagado en su portada: se
    quitan sus artículos y apariencias de cada historia antes de puntuar.
    `source_orders` decide qué artículo encabeza cada historia según su
    categoría: las deportivas usan «deportes» y el resto «general».
    """
    categories = _feed_categories(view_key)
    since = now - timedelta(hours=settings.feed_window_hours)
    bundles = _stories_for_feed(
        conn, since, categories, with_embeddings
    )
    bundles = [
        filtered
        for filtered in (
            _without_excluded(bundle, excluded) for bundle in bundles
        )
        if filtered is not None
    ]
    bundles = [
        filtered
        for filtered in (feed_version(bundle) for bundle in bundles)
        if filtered is not None
    ]
    if view_key == "general":
        bundles = [
            bundle
            for bundle in bundles
            if not _is_routine_match_bundle(bundle)
        ]
    orders = source_orders or {}
    bundles = [
        apply_source_order(
            bundle,
            orders.get(
                "deportes" if _is_sports(bundle) else "general", ()
            ),
        )
        for bundle in bundles
    ]
    if view_key == "deportes":
        bundles = [bundle for bundle in bundles if _is_sports(bundle)]
    elif view_key == "nacional":
        bundles = [
            bundle
            for bundle in bundles
            if not _is_sports(bundle) and not _is_international(bundle)
        ]
    elif view_key == "internacional":
        bundles = [
            bundle for bundle in bundles if _is_international(bundle)
        ]
    weight = (
        storage.relevance_weight(conn) if conn is not None else None
    )
    ranked = rank(
        bundles,
        settings,
        now,
        storage.unplaced_sources(conn),
        _RELEVANCE_WEIGHT if weight is None else weight,
    )
    if view_key == "general":
        ranked = _front_page_order(conn, ranked, now)
        ranked = _basketball_last(ranked)
    elif view_key == "internacional":
        ranked = sorted(
            ranked,
            key=lambda story: (
                _international_key(story, now),
                story.bundle.updated_at,
            ),
            reverse=True,
        )
    return ranked[offset : offset + limit]


def _front_page_order(
    conn,
    ranked: Sequence[models.RankedStory],
    now: datetime,
) -> list[models.RankedStory]:
    """Mezcla la Portada: cada 5.ª posición para la selección internacional.

    Las no internacionales van por nota en el resto de posiciones. Si la
    selección se agota, siguen las no internacionales; agotadas estas, el
    resto de la selección y al final las internacionales no seleccionadas.
    """
    national: list[models.RankedStory] = []
    international: list[models.RankedStory] = []
    for story in ranked:
        if _is_international(story.bundle):
            international.append(story)
        else:
            national.append(story)
    international.sort(
        key=lambda story: (
            _international_key(story, now),
            story.bundle.updated_at,
        ),
        reverse=True,
    )
    selected: list[models.RankedStory] = []
    rest: list[models.RankedStory] = []
    for story in international:
        if _is_front_international(story.bundle, now):
            selected.append(story)
        else:
            rest.append(story)
    needed_ids = [
        story.bundle.id
        for story in [
            *national[:_SPREAD_HEAD_SIZE],
            *selected[:_SPREAD_HEAD_SIZE],
        ]
    ]
    vectors = storage.story_vectors(conn, needed_ids)
    national = _spread_subjects(national, vectors, _SPREAD_PLACES)
    selected = _spread_subjects(
        selected, vectors, _SPREAD_PLACES // _SPREAD_INTERNATIONAL_EVERY
    )
    result: list[models.RankedStory] = []
    national_index = 0
    selected_index = 0
    while national_index < len(national) or selected_index < len(selected):
        position = len(result)
        slot = (position + 1) % _FRONT_INTERNATIONAL_EVERY
        if slot == 0 and selected_index < len(selected):
            result.append(selected[selected_index])
            selected_index += 1
        elif national_index < len(national):
            result.append(national[national_index])
            national_index += 1
        else:
            result.append(selected[selected_index])
            selected_index += 1
    result.extend(rest)
    return result


def _spread_subjects(
    stories: Sequence[models.RankedStory],
    vectors: Mapping[int, np.ndarray],
    places: int,
) -> list[models.RankedStory]:
    """Aplaza las historias casi iguales según cuántas parecidas ya salieron.

    Solo se reordenan las 80 primeras; el resto queda detrás sin cambios.
    La clave suma `places` por cada parecida previa (hasta 3) y el índice
    desempata de forma estable. Una historia sin vector no cuenta parecidas.
    """
    head = list(stories[:_SPREAD_HEAD_SIZE])
    tail = list(stories[_SPREAD_HEAD_SIZE:])
    scored: list[tuple[int, int, models.RankedStory]] = []
    seen_vectors: list[np.ndarray] = []
    for index, story in enumerate(head):
        vector = vectors.get(story.bundle.id)
        similar = 0
        if vector is not None:
            for previous in seen_vectors:
                similarity = _cosine_similarity(previous, vector)
                if similarity > _SPREAD_SIMILAR_COSINE:
                    similar += 1
                    if similar >= _SPREAD_MAX_SIMILAR:
                        break
            seen_vectors.append(vector)
        scored.append((index + places * similar, index, story))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [story for _key, _index, story in scored] + tail


def _cosine_similarity(first: np.ndarray, second: np.ndarray) -> float:
    first_norm = float(np.linalg.norm(first))
    second_norm = float(np.linalg.norm(second))
    if first_norm == 0.0 or second_norm == 0.0:
        return 0.0
    return float(np.dot(first, second) / (first_norm * second_norm))


def _is_front_international(
    bundle: models.StoryBundle, now: datetime
) -> bool:
    """¿Entra en la selección internacional de la Portada?"""
    recent_sources = _recent_sources(bundle.articles, now)
    if recent_sources < _FRONT_INTERNATIONAL_MIN_SOURCES:
        return False
    return _dominant_topic(bundle) not in _FRONT_SOFT_TOPICS


def _basketball_last(
    ranked: Sequence[models.RankedStory],
) -> list[models.RankedStory]:
    """Pasa el baloncesto menor al final de la portada en la que le toca salir.

    El de interés general compite por su nota, como cualquier noticia.
    No cambia qué historias entran en cada portada, solo su sitio en ella.
    """
    result: list[models.RankedStory] = []
    for start in range(0, len(ranked), FRONT_PAGE_SIZE):
        page = ranked[start : start + FRONT_PAGE_SIZE]
        # `sorted` es estable: cada grupo conserva su orden por nota.
        result.extend(
            sorted(
                page,
                key=lambda item: _is_basketball(item.bundle)
                and not _is_wide_basketball(item.bundle),
            )
        )
    return result


def _stories_for_feed(
    conn,
    since: datetime,
    categories: set[str] | None,
    with_embeddings: bool,
) -> list[models.StoryBundle]:
    """Llama a `stories_for_feed` una vez por argumentos dentro de una pasada."""
    memo = _FEED_MEMO.get()
    if memo is None:
        return storage.stories_for_feed(
            conn, since, categories, with_embeddings
        )
    key = (
        since,
        None if categories is None else frozenset(categories),
        with_embeddings,
    )
    if key not in memo:
        memo[key] = storage.stories_for_feed(
            conn, since, categories, with_embeddings
        )
    return memo[key]


def feed_version(bundle: models.StoryBundle) -> models.StoryBundle | None:
    """Historia sin opinión, lotería ni portadas en papel; None si no queda nada."""
    filtered: models.StoryBundle | None = bundle
    for without in (_without_opinion, _without_lottery, _without_front_page):
        if filtered is None:
            return None
        filtered = without(filtered)
    return filtered


def story_view(
    conn,
    settings: Settings,
    story_id: int,
    now: datetime,
    source_orders: Mapping[str, Sequence[str]] | None = None,
) -> models.RankedStory:
    """Historia concreta con su nota y explicación.

    La categoría de la historia decide qué orden de medios se aplica.
    """
    bundle = storage.story_detail(conn, story_id)
    orders = source_orders or {}
    bundle = apply_source_order(
        bundle,
        orders.get("deportes" if _is_sports(bundle) else "general", ()),
    )
    weight = storage.relevance_weight(conn)
    return rank(
        [bundle],
        settings,
        now,
        storage.unplaced_sources(conn),
        _RELEVANCE_WEIGHT if weight is None else weight,
    )[0]


def apply_source_order(
    bundle: models.StoryBundle, order: tuple[str, ...]
) -> models.StoryBundle:
    """Reordena los artículos de una historia según los medios de la cuenta.

    Los medios de `order` van primero en ese orden; los demás quedan detrás en
    su orden anterior. El título pasa a ser el del primer artículo. Con un
    orden vacío se devuelve la misma historia.
    """
    if not order:
        return bundle
    priority = {source_id: index for index, source_id in enumerate(order)}
    articles = tuple(
        sorted(
            bundle.articles,
            key=lambda article: priority.get(
                article.source_id, len(order)
            ),
        )
    )
    if not articles:
        return bundle
    return replace(
        bundle, title=articles[0].title, articles=articles
    )


def _without_excluded(
    bundle: models.StoryBundle, excluded: frozenset[str]
) -> models.StoryBundle | None:
    """Quita de una historia los artículos de los medios excluidos.

    Conserva el título original. Si no queda ningún artículo, la historia
    desaparece del feed (`None`).
    """
    if not excluded:
        return bundle
    articles = tuple(
        article
        for article in bundle.articles
        if article.source_id not in excluded
    )
    if not articles:
        return None
    return replace(
        bundle,
        articles=articles,
        appearances=tuple(
            appearance
            for appearance in bundle.appearances
            if appearance.source_id not in excluded
        ),
        # Nombres de todos los medios: el orden temporal puede incluir uno excluido.
        source_times=source_times(bundle),
    )


def _without_opinion(
    bundle: models.StoryBundle,
) -> models.StoryBundle | None:
    """Quita los artículos de opinión de una historia de noticias.

    Una historia solo de opinión desaparece de la portada; si mezcla noticia y
    opinión, se queda con las noticias. La sección Opinión no pasa por aquí.
    """
    articles = tuple(
        article for article in bundle.articles if not models.is_opinion(article)
    )
    if len(articles) == len(bundle.articles):
        return bundle
    if not articles:
        return None
    keep_ids = {article.id for article in articles}
    return replace(
        bundle,
        title=articles[0].title,
        articles=articles,
        appearances=tuple(
            appearance
            for appearance in bundle.appearances
            if appearance.article_id in keep_ids
        ),
    )


def _is_routine_match_bundle(bundle: models.StoryBundle) -> bool:
    """¿Crónica, directo, previa o resumen rutinario de partido o liga menor?

    Se filtra solo de la Portada general: Deportes conserva estas historias.
    """
    if not _is_sports(bundle) or not bundle.articles:
        return False
    routine = sum(
        1
        for article in bundle.articles
        if models.is_routine_match_coverage(article)
    )
    return routine * 3 >= len(bundle.articles)


def _without_lottery(
    bundle: models.StoryBundle,
) -> models.StoryBundle | None:
    """Quita los resultados automáticos de sorteos (Bonoloto, Primitiva...).

    No son noticia: son páginas de servicio/publicidad encubierta de los
    medios. Una historia solo de resultados desaparece del feed; si mezcla
    noticia y resultado, se queda con la noticia.
    """
    articles = tuple(
        article
        for article in bundle.articles
        if not models.is_lottery_result(article)
    )
    if len(articles) == len(bundle.articles):
        return bundle
    if not articles:
        return None
    keep_ids = {article.id for article in articles}
    return replace(
        bundle,
        title=articles[0].title,
        articles=articles,
        appearances=tuple(
            appearance
            for appearance in bundle.appearances
            if appearance.article_id in keep_ids
        ),
    )


def _without_front_page(
    bundle: models.StoryBundle,
) -> models.StoryBundle | None:
    """Quita la galería diaria «Portada del <día>» de los medios.

    Es la foto de la primera página del propio periódico, no una noticia. Una
    historia solo de portadas fechadas desaparece; si mezcla noticia, se queda
    con la noticia.
    """
    articles = tuple(
        article
        for article in bundle.articles
        if not models.is_front_page_summary(article)
    )
    if len(articles) == len(bundle.articles):
        return bundle
    if not articles:
        return None
    keep_ids = {article.id for article in articles}
    return replace(
        bundle,
        title=articles[0].title,
        articles=articles,
        appearances=tuple(
            appearance
            for appearance in bundle.appearances
            if appearance.article_id in keep_ids
        ),
    )


def source_times(bundle: models.StoryBundle) -> dict[str, datetime]:
    """Hora de cada medio en la historia: su artículo más antiguo."""
    if bundle.source_times is not None:
        return dict(bundle.source_times)
    times: dict[str, datetime] = {}
    for item in bundle.articles:
        previous = times.get(item.source_id)
        if previous is None or item.first_seen < previous:
            times[item.source_id] = item.first_seen
    return times


def components(
    bundle: models.StoryBundle,
    settings: Settings,
    now: datetime,
    unplaced: frozenset[str],
) -> tuple[float, float]:
    """Partes de la nota: atención en logaritmo y trascendencia con tope."""
    attention, _contributions = _attention(bundle, settings, now, unplaced)
    return _attention_score(attention), _capped_relevance(bundle, now)


def _ranked_story(
    bundle: models.StoryBundle,
    settings: Settings,
    now: datetime,
    unplaced_sources: frozenset[str],
    relevance_weight: float,
) -> models.RankedStory:
    attention, contributions = _attention(
        bundle, settings, now, unplaced_sources
    )
    relevance = _capped_relevance(bundle, now)
    score = _attention_score(attention) + relevance_weight * relevance

    fragments: list[tuple[str, float]] = []
    if len(contributions) >= 2:
        fragments.append(
            (f"en {len(contributions)} portadas", _attention_score(attention))
        )
    opening = _opening_source_id(bundle)
    if opening is not None:
        without = attention - contributions.get(opening, 0.0)
        drop = _attention_score(attention) - _attention_score(without)
        name = bundle.source_names.get(opening, opening)
        fragments.append((f"abre {name}", drop))
    if bundle.relevance is not None:
        fragments.append(
            ("trascendencia", relevance_weight * relevance)
        )

    # Una aportación nula no explica la nota y solo ocuparía un hueco de la
    # lista de motivos, así que se descarta antes de ordenar y recortar.
    fragments = [item for item in fragments if item[1] != 0.0]
    fragments.sort(key=lambda item: abs(item[1]), reverse=True)
    return models.RankedStory(
        bundle=bundle,
        score=score,
        explanation=tuple(fragments[:_MAX_EXPLANATION_ITEMS]),
    )


def _attention(
    bundle: models.StoryBundle,
    settings: Settings,
    now: datetime,
    unplaced_sources: frozenset[str],
) -> tuple[float, dict[str, float]]:
    """Atención total y la aportación de cada medio en la última portada.

    Cada medio cuenta una sola vez, por el mejor valor de sus artículos en
    portada. Los medios sin portada (`unplaced_sources`) dan un voto fijo, que
    también cae con la edad.
    """
    articles = {article.id: article for article in bundle.articles}
    best: dict[str, float] = {}
    for appearance in bundle.appearances:
        if appearance.position is None:
            continue
        article = articles.get(appearance.article_id)
        if article is None:
            continue
        value = _decay(article.first_seen, settings, now) / (
            1.0 + appearance.position / _POSITION_SCALE
        )
        best[appearance.source_id] = max(
            value, best.get(appearance.source_id, 0.0)
        )
    for article in bundle.articles:
        if article.source_id in unplaced_sources:
            value = _UNPLACED_VOTE * _decay(article.first_seen, settings, now)
            best[article.source_id] = max(
                value, best.get(article.source_id, 0.0)
            )
    return sum(best.values()), best


def _decay(first_seen: datetime, settings: Settings, now: datetime) -> float:
    """Caída de la atención: 1 hasta las 12 h y luego se reduce a la mitad
    cada `H` horas, con `H` proporcional al cociente de los pesos."""
    age_h = (now - first_seen).total_seconds() / _SECONDS_PER_HOUR
    freshness = float(settings.weights.freshness)
    if freshness == 0.0:
        return 1.0
    if age_h <= _NEWS_GRACE_H:
        return 1.0
    editorial = float(settings.weights.editorial)
    decay_h = max(
        _MIN_DECAY_H,
        _NEWS_GRACE_H * (editorial / freshness) / _DEFAULT_WEIGHT_RATIO,
    )
    return 0.5 ** ((age_h - _NEWS_GRACE_H) / decay_h)


def _attention_score(attention: float) -> float:
    """Parte de la nota que aporta la atención de los medios."""
    return math.log(1.0 + attention)


def _capped_relevance(bundle: models.StoryBundle, now: datetime) -> float:
    """Trascendencia de la historia, con el tope si no está confirmada.

    Si en las últimas 24 h la publica un solo medio (o ninguno), como mucho
    5: una exclusiva sin confirmar no abre la Portada.
    """
    base = (
        _DEFAULT_RELEVANCE
        if bundle.relevance is None
        else float(bundle.relevance)
    )
    if _recent_sources(bundle.articles, now) <= 1:
        return min(base, _UNCONFIRMED_RELEVANCE_MAX)
    return base


def _is_sports(bundle: models.StoryBundle) -> bool:
    """Una historia es deportiva si «deportes» es su tema más frecuente.

    Se decide por tema y no por medio: Marca y AS también publican política o
    sociedad. Las historias aún sin etiquetar no entran hasta que la IA las etiquete.
    """
    topics = [article.topic for article in bundle.articles if article.topic]
    if not topics:
        return False
    counts = Counter(topics)
    return counts[_SPORTS_TOPIC] == max(counts.values())


def _is_international(bundle: models.StoryBundle) -> bool:
    """Historia no deportiva con mayoría de artículos de ámbito internacional.

    Los artículos sin ámbito no cuentan; un empate o ninguno deja la historia
    como nacional.
    """
    if _is_sports(bundle):
        return False
    scoped = [
        article.scope for article in bundle.articles if article.scope
    ]
    if not scoped:
        return False
    international = sum(
        1 for scope in scoped if scope == "internacional"
    )
    return international * 2 > len(scoped)


def _affects_spain(articles: Sequence[models.Article]) -> bool:
    """¿Al menos un 25 % de los artículos son de España o la mencionan?"""
    if not articles:
        return False
    relevant = sum(
        1
        for article in articles
        if (article.scope and article.scope != "internacional")
        or _mentions_spain(article)
    )
    return relevant / len(articles) >= _SPAIN_SHARE


def _mentions_spain(article: models.Article) -> bool:
    """¿El título, la entradilla o alguna entidad menciona España?"""
    texts = [article.title, article.summary, *article.entities]
    return any(text and _SPAIN_WORD_RE.search(text) for text in texts)


def _recent_articles(
    articles: Sequence[models.Article], now: datetime
) -> list[models.Article]:
    """Artículos publicados en la ventana internacional."""
    since = now - timedelta(hours=_INTERNATIONAL_WINDOW_H)
    return [
        article
        for article in articles
        if since <= article.first_seen <= now
    ]


def _recent_sources(
    articles: Sequence[models.Article], now: datetime
) -> int:
    """Medios distintos con algún artículo dentro de la ventana."""
    recent = _recent_articles(articles, now)
    return len({article.source_id for article in recent})


def _international_key(
    story: models.RankedStory, now: datetime
) -> float:
    """Nota internacional: la nota más `log(1.5)` si afecta a España."""
    recent = _recent_articles(story.bundle.articles, now)
    bonus = math.log(_SPAIN_FACTOR) if _affects_spain(recent) else 0.0
    return story.score + bonus


def _dominant_topic(bundle: models.StoryBundle) -> str:
    """Tema más frecuente de la historia; sin temas, «otros»."""
    topics = [article.topic for article in bundle.articles if article.topic]
    if not topics:
        return _DEFAULT_TOPIC
    counts = Counter(topics)
    dominant = topics[0]
    for topic in topics[1:]:
        if counts[topic] > counts[dominant]:
            dominant = topic
    return dominant


def _is_basketball(bundle: models.StoryBundle) -> bool:
    """Historia deportiva con al menos la mitad de sus artículos de baloncesto."""
    if not _is_sports(bundle):
        return False
    basketball = sum(
        1 for article in bundle.articles if models.is_basketball(article)
    )
    return basketball * 2 >= len(bundle.articles)


def _is_wide_basketball(bundle: models.StoryBundle) -> bool:
    """Baloncesto de interés general: lo publican muchos medios distintos."""
    n_sources = len({article.source_id for article in bundle.articles})
    return n_sources >= _WIDE_BASKETBALL_SOURCES and _is_basketball(bundle)


def _opening_source_id(bundle: models.StoryBundle) -> str | None:
    for appearance in bundle.appearances:
        if appearance.position == 0:
            return appearance.source_id
    return None


def _feed_categories(view_key: str) -> set[str] | None:
    """Categorías de medios que entran en una vista; `None` son todas."""
    if view_key in ("general", "nacional", "internacional"):
        return {"general"}
    if view_key == "deportes":
        return None
    raise UnknownView(
        f"Vista '{view_key}' no existe; usa general, nacional, "
        "internacional o deportes"
    )
