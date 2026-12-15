"""Puntuación y ordenación de historias para el feed.

Combina el interés del usuario, la importancia editorial (cuántos medios la
llevan y en qué posición) y la frescura. Monta además el feed de cada vista
a partir de las historias guardadas.
"""

import math
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta

from . import interest, models, storage, userdata
from .config import Settings

_SECONDS_PER_HOUR = 3600.0
_HALF_LIFE_BASE = 0.5
_DEFAULT_POSITION = 30
_COVERAGE_WEIGHT = 0.6
_POSITION_WEIGHT = 0.4
_COVERAGE_SCALE = 3.0
_POSITION_SCALE = 5.0
_RECENT_THRESHOLD = 0.5
_MAX_EXPLANATION_ITEMS = 5
_DEFAULT_KIND = "otros"
_SPORTS_TOPIC = "deportes"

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


def editorial_score(bundle: models.StoryBundle) -> float:
    """Importancia editorial de una historia, entre 0 y 1."""
    n, p = _coverage(bundle)
    coverage, position = _editorial_parts(n, p)
    return coverage + position


def freshness_score(
    bundle: models.StoryBundle,
    now: datetime,
    half_lives_h: dict[str, float],
) -> float:
    """Frescura de una historia en (0, 1], según su tipo dominante."""
    if _DEFAULT_KIND not in half_lives_h:
        raise ValueError(
            "half_lives_h debe incluir la clave 'otros' como valor por "
            "defecto para los tipos sin vida media propia"
        )
    kind = _dominant_kind(bundle)
    half_life = half_lives_h.get(kind, half_lives_h[_DEFAULT_KIND])
    age_h = max(
        0.0, (now - bundle.first_seen).total_seconds() / _SECONDS_PER_HOUR
    )
    return _HALF_LIFE_BASE ** (age_h / half_life)


def rank(
    bundles: Sequence[models.StoryBundle],
    profile: models.InterestProfile | None,
    settings: Settings,
    now: datetime,
    use_interest: bool,
) -> list[models.RankedStory]:
    """Puntúa y ordena las historias; el desempate es la más actualizada."""
    weights = _effective_weights(settings, use_interest)
    ranked = [
        _ranked_story(bundle, profile, settings, weights, now, use_interest)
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
    user_id: int | None = None,
    excluded: frozenset[str] = frozenset(),
    with_embeddings: bool | None = None,
    source_orders: Mapping[str, Sequence[str]] | None = None,
) -> list[models.RankedStory]:
    """Historias de una vista de una cuenta, puntuadas y paginadas.

    Los vectores de los artículos solo se leen si la vista usa el interés,
    salvo que `with_embeddings` lo fuerce (Opinión los necesita).

    `excluded` son los medios que esa cuenta ha apagado en su portada: se
    quitan sus artículos y apariencias de cada historia antes de puntuar.
    `source_orders` decide qué artículo encabeza cada historia según su
    categoría: las deportivas usan «deportes» y el resto «general».
    """
    categories, story_ids, use_interest = _feed_spec(conn, view_key, user_id)
    since = now - timedelta(hours=settings.feed_window_hours)
    if with_embeddings is None:
        with_embeddings = use_interest
    bundles = _stories_for_feed(
        conn, since, categories, story_ids, with_embeddings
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
        for filtered in (_without_opinion(bundle) for bundle in bundles)
        if filtered is not None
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
    profile = userdata.load_profile(conn, user_id)
    ranked = rank(bundles, profile, settings, now, use_interest)
    return ranked[offset : offset + limit]


def _stories_for_feed(
    conn,
    since: datetime,
    categories: set[str] | None,
    story_ids: set[int] | None,
    with_embeddings: bool,
) -> list[models.StoryBundle]:
    """Llama a `stories_for_feed` una vez por argumentos dentro de una pasada."""
    memo = _FEED_MEMO.get()
    if memo is None:
        return storage.stories_for_feed(
            conn, since, categories, story_ids, with_embeddings
        )
    key = (
        since,
        None if categories is None else frozenset(categories),
        None if story_ids is None else frozenset(story_ids),
        with_embeddings,
    )
    if key not in memo:
        memo[key] = storage.stories_for_feed(
            conn, since, categories, story_ids, with_embeddings
        )
    return memo[key]


def story_view(
    conn,
    settings: Settings,
    story_id: int,
    now: datetime,
    user_id: int | None = None,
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
    profile = userdata.load_profile(conn, user_id)
    return rank([bundle], profile, settings, now, True)[0]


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
    return models.StoryBundle(
        id=bundle.id,
        title=articles[0].title,
        first_seen=bundle.first_seen,
        updated_at=bundle.updated_at,
        articles=articles,
        appearances=bundle.appearances,
        source_names=bundle.source_names,
        source_times=bundle.source_times,
        generated_title=bundle.generated_title,
        generated_at=bundle.generated_at,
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
    return models.StoryBundle(
        id=bundle.id,
        title=bundle.title,
        first_seen=bundle.first_seen,
        updated_at=bundle.updated_at,
        articles=articles,
        appearances=tuple(
            appearance
            for appearance in bundle.appearances
            if appearance.source_id not in excluded
        ),
        # Nombres de todos los medios: el orden temporal puede incluir uno excluido.
        source_names=bundle.source_names,
        source_times=source_times(bundle),
        generated_title=bundle.generated_title,
        generated_at=bundle.generated_at,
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
    return models.StoryBundle(
        id=bundle.id,
        title=articles[0].title,
        first_seen=bundle.first_seen,
        updated_at=bundle.updated_at,
        articles=articles,
        appearances=tuple(
            appearance
            for appearance in bundle.appearances
            if appearance.article_id in keep_ids
        ),
        source_names=bundle.source_names,
        source_times=bundle.source_times,
        generated_title=bundle.generated_title,
        generated_at=bundle.generated_at,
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


def _ranked_story(
    bundle: models.StoryBundle,
    profile: models.InterestProfile | None,
    settings: Settings,
    weights: tuple[float, float, float],
    now: datetime,
    use_interest: bool,
) -> models.RankedStory:
    wi, we, wf = weights
    n, p = _coverage(bundle)
    coverage_part, position_part = _editorial_parts(n, p)
    freshness = freshness_score(bundle, now, settings.half_lives_h)
    mean_interest, interest_explanation = _bundle_interest(
        bundle, profile, settings, use_interest
    )

    score = wi * mean_interest + we * (coverage_part + position_part)
    score += wf * freshness

    fragments = _interest_fragments(interest_explanation, mean_interest, wi)
    if n >= 2:
        fragments.append((f"en {n} portadas", we * coverage_part))
    if p == 0:
        source_id = _opening_source_id(bundle)
        if source_id is not None:
            name = bundle.source_names.get(source_id, source_id)
            fragments.append((f"abre {name}", we * position_part))
    if freshness >= _RECENT_THRESHOLD:
        fragments.append(("reciente", wf * freshness))

    # Una aportación nula no explica la nota y solo ocuparía un hueco de la
    # lista de motivos, así que se descarta antes de ordenar y recortar.
    fragments = [item for item in fragments if item[1] != 0.0]
    fragments.sort(key=lambda item: abs(item[1]), reverse=True)
    return models.RankedStory(
        bundle=bundle,
        score=score,
        explanation=tuple(fragments[:_MAX_EXPLANATION_ITEMS]),
    )


def _interest_fragments(
    explanation: Sequence[tuple[str, float]],
    mean_interest: float,
    weight: float,
) -> list[tuple[str, float]]:
    """Reparte la aportación del interés entre sus etiquetas.

    `interest` explica cada rasgo por separado, no la nota final; se reescalan
    los valores para que en conjunto sumen `weight * mean_interest`.
    """
    raw_total = sum(value for _, value in explanation)
    if raw_total == 0.0:
        return []
    total = weight * mean_interest
    return [
        (label, total * value / raw_total) for label, value in explanation
    ]


def _coverage(bundle: models.StoryBundle) -> tuple[int, int]:
    """Número de fuentes distintas y menor posición de sus apariencias."""
    n = len({article.source_id for article in bundle.articles})
    positions = [
        appearance.position
        for appearance in bundle.appearances
        if appearance.position is not None
    ]
    p = min(positions) if positions else _DEFAULT_POSITION
    return n, p


def _editorial_parts(n: int, p: int) -> tuple[float, float]:
    coverage = 0.0
    if n >= 2:
        coverage = _COVERAGE_WEIGHT * (
            1.0 - math.exp(-(n - 1) / _COVERAGE_SCALE)
        )
    position = _POSITION_WEIGHT / (1.0 + p / _POSITION_SCALE)
    return coverage, position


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


def _dominant_kind(bundle: models.StoryBundle) -> str:
    kinds = [article.kind for article in bundle.articles if article.kind]
    if not kinds:
        return _DEFAULT_KIND
    counts = Counter(kinds)
    dominant = kinds[0]
    for kind in kinds[1:]:
        if counts[kind] > counts[dominant]:
            dominant = kind
    return dominant


def _effective_weights(
    settings: Settings, use_interest: bool
) -> tuple[float, float, float]:
    weights = settings.weights
    wi = float(weights.interest)
    we = float(weights.editorial)
    wf = float(weights.freshness)
    if not use_interest:
        denominator = we + wf
        if denominator > 0:
            factor = (wi + we + wf) / denominator
            we *= factor
            wf *= factor
        wi = 0.0
    return wi, we, wf


def _bundle_interest(
    bundle: models.StoryBundle,
    profile: models.InterestProfile | None,
    settings: Settings,
    use_interest: bool,
) -> tuple[float, tuple[tuple[str, float], ...]]:
    if not use_interest or profile is None:
        return 0.0, ()

    scores: list[float] = []
    best_abs = -1.0
    best_explanation: tuple[tuple[str, float], ...] = ()
    for article in bundle.articles:
        if article.embedding is None:
            continue
        score, explanation = interest.interest_score(
            article, profile, settings.interest
        )
        scores.append(score)
        if abs(score) > best_abs:
            best_abs = abs(score)
            best_explanation = tuple(explanation)
    if not scores:
        return 0.0, ()
    return sum(scores) / len(scores), best_explanation


def _opening_source_id(bundle: models.StoryBundle) -> str | None:
    for appearance in bundle.appearances:
        if appearance.position == 0:
            return appearance.source_id
    return None


def _feed_spec(
    conn, view_key: str, user_id: int | None = None
) -> tuple[set[str] | None, set[int] | None, bool]:
    if view_key == "para-mi":
        return {"general"}, None, True
    if view_key == "general":
        return {"general"}, None, False
    if view_key == "deportes":
        # Deportes se ordena como Portada: sin interés personal.
        return None, None, False
    if (
        view_key.startswith("v")
        and view_key[1:].isascii()
        and view_key[1:].isdecimal()
    ):
        view_id = int(view_key[1:])
        if user_id is not None and any(
            view.id == view_id
            for view in userdata.list_views(conn, user_id)
        ):
            return None, userdata.view_story_ids(conn, view_id), True

    raise UnknownView(
        f"Vista '{view_key}' no existe; "
        "usa para-mi, general, deportes o v<id>"
    )
