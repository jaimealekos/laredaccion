"""Agrupación de artículos etiquetados en historias.

Compara cada artículo con los miembros recientes de las historias (los tres
vecinos más cercanos), cierra las historias que pierden coherencia y solo en
la franja dudosa pregunta a DeepSeek si dos titulares cuentan el mismo hecho.
"""

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta

import numpy as np

from . import models, storage
from .ai_client import AIClient, AIError
from .config import ClusterParams

_LOGGER = logging.getLogger(__name__)

_MAX_ARTICLES = 500
_DOUBT_BATCH = 30
_ASK_KIND = "cluster"
# La fusión de historias duplicadas es otra función con su propio gasto.
_MERGE_KIND = "merge"
# Vecinos recientes que puntúan una historia y relleno si tiene menos.
_NEIGHBOURS = 3
_NEIGHBOUR_FLOOR = 0.45
# Una historia con menos miembros recientes no se cierra por coherencia.
_MIN_COHERENCE_ARTICLES = 8
# Margen extra de coherencia que se exige al unir dos historias.
_MERGE_COHERENCE_MARGIN = 0.04
# Titulares distintos con que se presenta cada historia a la IA.
_HEADLINES_PER_STORY = 3
# Miembros más nuevos que deciden el tema de una historia.
_TOPIC_MEMBERS = 15
# Tope de pares de fusión que se consultan en un ciclo.
_MAX_MERGE_PAIRS = 60

_SYSTEM_PROMPT = (
    "Decide si cada titular cuenta el mismo hecho concreto que la historia: "
    "mismo protagonista, mismo lugar y mismo suceso, aunque el titular "
    "destaque un ángulo distinto o una reacción o consecuencia directa de ese "
    "mismo acontecimiento (por ejemplo, una renuncia y la reacción de otro "
    "partido, o una intervención parlamentaria y el abandono del hemiciclo). "
    "Compartir tema general, palabras como asalto, robo o vivienda, o un "
    "nombre no basta. Si los protagonistas son personas distintas, o uno es "
    "una noticia deportiva sobre un partido o una jugada y el otro un suceso, "
    "no es el mismo hecho. Dos crónicas, directos, resúmenes o previas de "
    "partidos distintos tampoco son el mismo hecho, aunque sean de la misma "
    "liga o jornada, compartan equipo o competición o hablen ambos de fútbol: "
    "solo es el mismo si es el mismo partido (los mismos dos equipos). "
    "Responde solo con JSON con el esquema "
    '{"same": [números de los pares que sí son el mismo hecho]}.'
)

_MERGE_SYSTEM_PROMPT = (
    "Decide si cada par de historias pertenece a la misma noticia o al mismo "
    "acontecimiento central, aunque una sea de seguimiento, reacción, "
    "declaración o consecuencia directa de ese mismo acontecimiento. Incluye "
    "las reacciones y repercusiones inmediatas del hecho principal (por "
    "ejemplo, la renuncia o dimisión de un político y las reacciones de otros "
    "partidos, o una intervención en el Parlamento y el abandono del "
    "hemiciclo de un grupo). También es la misma si ambas recogen el mismo "
    "anuncio, informe, rueda de prensa o decisión oficial, aunque cada "
    "titular destaque un dato, un aspecto o una parte distinta de ese mismo "
    "anuncio (por ejemplo, un balance y una previsión presentados juntos, o "
    "varios asuntos anunciados a la vez por el mismo organismo). No es la "
    "misma si solo comparten protagonista, institución, lugar o tema pero son "
    "hechos distintos sin un mismo acontecimiento central y sin relación "
    "directa de causa o reacción (por ejemplo, dos declaraciones de días "
    "distintos sobre asuntos distintos, o previsiones del tiempo de ciudades "
    "o días distintos). Dos crónicas, directos, resúmenes o previas de "
    "partidos distintos no son la misma noticia aunque sean de la misma liga "
    "o jornada o compartan equipo o competición; el mismo partido sí. "
    "Responde solo con JSON con el esquema "
    '{"same": [números de los pares que sí son el mismo hecho]}.'
)

# Un rechazo caduca aunque las historias no cambien: así un «no es la misma»
# antiguo no bloquea para siempre una historia que luego resulta duplicada.
_MERGE_REJECTION_TTL = timedelta(hours=6)


def decide(similarity: float, params: ClusterParams) -> str:
    """Clasifica una similitud de coseno como "same", "doubt" o "new"."""
    if similarity >= params.same_threshold:
        return "same"
    if similarity >= params.doubt_threshold:
        return "doubt"
    return "new"


def decide_for(
    article: models.Article,
    story: models.StoryRef,
    similarity: float,
    params: ClusterParams,
) -> str:
    """Como `decide`, pero un tema distinto nunca se acepta sin preguntar a la IA."""
    result = decide(similarity, params)
    if (
        result == "same"
        and article.topic
        and story.topic
        and article.topic != story.topic
    ):
        return "doubt"
    if (
        result == "same"
        and article.topic == "deportes"
        and story.topic == "deportes"
    ):
        # Crónicas de partidos distintos comparten vocabulario y vector; que
        # la IA confirme que es el mismo partido antes de unirlas.
        return "doubt"
    return result


def build_same_prompt(
    pairs: Sequence[tuple[models.Article, models.StoryRef]],
    headlines: dict[int, list[str]] | None = None,
) -> tuple[str, str]:
    """Construye el sistema y el usuario para preguntar por varios pares.

    La historia se presenta con sus titulares (headlines[id]) separados por
    « / »; sin ellos, con su título.
    """
    lines = [
        f"{index}. Titular"
        f"{f' (tema: {article.topic})' if article.topic else ''}: "
        f"{article.title} | Historia"
        f"{f' (tema: {story.topic})' if story.topic else ''}: "
        f"{_story_text(story, headlines)}"
        for index, (article, story) in enumerate(pairs)
    ]
    user = (
        "Indica en qué pares el titular cuenta el mismo hecho concreto que "
        "la historia.\n\n"
        + "\n".join(lines)
        + '\n\nDevuelve {"same": [números de los pares que sí son el mismo hecho]} '
        + "(lista vacía si ninguno)."
    )
    return _SYSTEM_PROMPT, user


def _story_text(
    story: models.StoryRef, headlines: dict[int, list[str]] | None
) -> str:
    """Titulares de la historia separados por « / », o su título si no hay."""
    titles = (headlines or {}).get(story.id) or [story.title]
    return " / ".join(titles)


def parse_same_response(data: dict, n: int) -> list[bool]:
    """Convierte la lista de números de pares iguales en n booleanos.

    Se piden números y no un booleano por par porque el modelo se descuadraba
    (02/12: con 11 pares devolvió 19 booleanos). Números fuera de rango o no
    enteros se ignoran.
    """
    result = [False] * n
    values = data.get("same") if isinstance(data, dict) else None
    if not isinstance(values, list):
        return result
    for value in values:
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < n:
            result[value] = True
    return result


class _Story:
    """Historia abierta con sus miembros recientes en memoria."""

    def __init__(self, story_id: int, title: str) -> None:
        self.id = story_id
        self.title = title
        self.members: list[models.StoryMember] = []
        self.sum_vector: np.ndarray | None = None
        self.count = 0
        self.updated_at: datetime | None = None
        self.closed = False
        self._topic: str | None = None
        self._topic_dirty = True

    def add(self, member: models.StoryMember) -> None:
        """Añade un miembro reciente y actualiza suma, fecha y tema."""
        self.members.append(member)
        vector = np.asarray(member.embedding, dtype=np.float32)
        if self.sum_vector is None:
            self.sum_vector = vector.copy()
        else:
            self.sum_vector = self.sum_vector + vector
        self.count += 1
        if self.updated_at is None or member.first_seen > self.updated_at:
            self.updated_at = member.first_seen
        self._topic_dirty = True

    def vector(self) -> np.ndarray | None:
        """Media normalizada de sus miembros recientes."""
        if self.sum_vector is None or self.count == 0:
            return None
        norm = float(np.linalg.norm(self.sum_vector.astype(np.float64)))
        if norm == 0:
            return np.zeros_like(self.sum_vector)
        return (self.sum_vector / norm).astype(np.float32)


def _coherence(sum_vector: np.ndarray | None, k: int) -> float:
    """Coherencia media por pares; 1.0 con menos de 8 vectores."""
    if k < _MIN_COHERENCE_ARTICLES or sum_vector is None:
        return 1.0
    total = np.asarray(sum_vector, dtype=np.float64)
    return float((float(total @ total) - k) / (k * (k - 1)))


def _union_coherence(first: _Story, second: _Story) -> float:
    """Coherencia de la unión de los miembros recientes de dos historias."""
    if first.sum_vector is None or second.sum_vector is None:
        return 1.0
    total = first.sum_vector.astype(np.float64) + second.sum_vector.astype(
        np.float64
    )
    return _coherence(total, first.count + second.count)


def _story_topic(story: _Story) -> str | None:
    """Tema más frecuente entre sus miembros recientes más nuevos."""
    if not story._topic_dirty:
        return story._topic
    newest = sorted(
        story.members, key=lambda member: (member.first_seen, member.article_id)
    )[-_TOPIC_MEMBERS:]
    counts = Counter(member.topic for member in newest if member.topic)
    if counts:
        story._topic = min(counts, key=lambda topic: (-counts[topic], topic))
    else:
        story._topic = None
    story._topic_dirty = False
    return story._topic


def _story_ref(story: _Story) -> models.StoryRef:
    """Referencia ligera de la historia para las funciones de decisión."""
    vector = story.vector()
    if vector is None:
        vector = np.zeros(0, dtype=np.float32)
    return models.StoryRef(
        id=story.id,
        title=story.title,
        centroid=vector,
        updated_at=story.updated_at or datetime.min,
        topic=_story_topic(story),
    )


def _build_states(members: Sequence[models.StoryMember]) -> dict[int, _Story]:
    """Agrupa los miembros recientes por historia."""
    states: dict[int, _Story] = {}
    for member in members:
        story = states.get(member.story_id)
        if story is None:
            story = _Story(member.story_id, member.title)
            states[member.story_id] = story
        story.add(member)
    return states


def _headlines_for(
    story: _Story, query: np.ndarray | None
) -> list[str]:
    """Hasta 3 titulares distintos de los miembros más parecidos a `query`."""
    if query is None or not story.members:
        return []
    vector = np.asarray(query, dtype=np.float32)
    scored = [
        (float(np.dot(np.asarray(member.embedding, dtype=np.float32), vector)), member)
        for member in story.members
    ]
    scored.sort(
        key=lambda item: (
            -item[0],
            item[1].first_seen,
            item[1].article_id,
        )
    )
    titles: list[str] = []
    for _similarity, member in scored:
        if member.title not in titles:
            titles.append(member.title)
            if len(titles) >= _HEADLINES_PER_STORY:
                break
    return titles


def _best_match(
    article: models.Article,
    matrix: np.ndarray | None,
    count: int,
    row_story: np.ndarray | None,
    states: dict[int, _Story],
    allowed_ids: set[int] | None,
) -> tuple[int | None, float]:
    """Mejor historia por media de sus 3 vecinos recientes (relleno 0.45)."""
    if matrix is None or row_story is None or count == 0:
        return None, 0.0
    vector = np.asarray(article.embedding, dtype=np.float32)
    similarities = matrix[:count] @ vector
    indices = np.nonzero(similarities >= _NEIGHBOUR_FLOOR)[0]
    by_story: dict[int, list[float]] = {}
    for raw_index in indices.tolist():
        story_id = int(row_story[raw_index])
        if allowed_ids is not None and story_id not in allowed_ids:
            continue
        by_story.setdefault(story_id, []).append(float(similarities[raw_index]))
    if not by_story:
        return None, 0.0
    best_id: int | None = None
    best_score = 0.0
    for story_id, values in by_story.items():
        story = states.get(story_id)
        if story is None:
            continue
        values.sort(reverse=True)
        top = values[:_NEIGHBOURS]
        need = min(_NEIGHBOURS, story.count)
        if len(top) < need:
            top.extend([_NEIGHBOUR_FLOOR] * (need - len(top)))
        if not top:
            continue
        score = sum(top) / len(top)
        if (
            best_id is None
            or score > best_score
            or (score == best_score and story_id < best_id)
        ):
            best_id = story_id
            best_score = score
    if best_id is None:
        return None, 0.0
    return best_id, best_score


def _doubt_prompt(
    batch: Sequence[tuple[models.Article, int]],
    states: dict[int, _Story],
) -> tuple[str, str]:
    """Prompt de dudosos con los 3 titulares más parecidos a cada artículo."""
    pairs: list[tuple[models.Article, models.StoryRef]] = []
    headlines: dict[int, list[str]] = {}
    for index, (article, story_id) in enumerate(batch):
        story = states[story_id]
        vector = np.asarray(article.embedding, dtype=np.float32)
        headlines[index] = _headlines_for(story, vector)
        pairs.append((article, replace(_story_ref(story), id=index)))
    return build_same_prompt(pairs, headlines)


def cluster_pending(
    conn, ai: AIClient, params: ClusterParams, now: datetime
) -> models.ClusterStats:
    """Asigna los artículos pendientes a historias nuevas o existentes."""
    articles = storage.unclustered(conn, _MAX_ARTICLES)
    since = now - timedelta(hours=params.window_hours)
    members = storage.recent_members(conn, since)
    states = _build_states(members)

    capacity = len(members) + len(articles)
    matrix: np.ndarray | None = None
    row_story: np.ndarray | None = None
    count = 0
    if capacity > 0:
        if members:
            dimension = len(members[0].embedding)
        else:
            dimension = len(articles[0].embedding)
        matrix = np.empty((capacity, dimension), dtype=np.float32)
        row_story = np.empty(capacity, dtype=np.int64)
        for member in members:
            matrix[count] = np.asarray(member.embedding, dtype=np.float32)
            row_story[count] = member.story_id
            count += 1

    created_ids: set[int] = set()
    active_ids: set[int] = set()
    doubtful: list[tuple[models.Article, int]] = []
    new_stories = 0
    joined = 0

    def add_to_memory(article: models.Article, story_id: int) -> None:
        nonlocal count
        # También los anteriores a la ventana: tras una caída larga de la IA,
        # los atrasados del mismo hecho deben encontrarse entre sí.
        story = states.get(story_id)
        if story is None:
            story = _Story(story_id, article.title)
            states[story_id] = story
        member = models.StoryMember(
            article_id=article.id,
            story_id=story_id,
            title=article.title,
            topic=article.topic,
            first_seen=article.first_seen,
            embedding=np.asarray(article.embedding, dtype=np.float32),
        )
        story.add(member)
        if matrix is not None and row_story is not None:
            matrix[count] = member.embedding
            row_story[count] = story_id
            count += 1

    def create_story(article: models.Article) -> int:
        nonlocal new_stories
        story_id = storage.create_story(conn, article)
        new_stories += 1
        created_ids.add(story_id)
        active_ids.add(story_id)
        states.setdefault(story_id, _Story(story_id, article.title))
        add_to_memory(article, story_id)
        return story_id

    def place_rejected_doubt(article: models.Article) -> None:
        nonlocal joined
        best_id, score = _best_match(
            article, matrix, count, row_story, states, created_ids
        )
        if (
            best_id is not None
            and score >= params.same_threshold
            and decide_for(
                article, _story_ref(states[best_id]), score, params
            )
            == "same"
        ):
            storage.assign_story(conn, article.id, best_id)
            joined += 1
            active_ids.add(best_id)
            add_to_memory(article, best_id)
            return
        create_story(article)

    for article in articles:
        best_id, score = _best_match(
            article, matrix, count, row_story, states, None
        )
        if best_id is None:
            decision = "new"
        else:
            decision = decide_for(
                article, _story_ref(states[best_id]), score, params
            )
        if decision == "same":
            storage.assign_story(conn, article.id, best_id)
            joined += 1
            active_ids.add(best_id)
            add_to_memory(article, best_id)
        elif decision == "doubt":
            doubtful.append((article, best_id))
        else:
            create_story(article)

    asked_ai = 0
    for start in range(0, len(doubtful), _DOUBT_BATCH):
        batch = doubtful[start : start + _DOUBT_BATCH]
        system, user = _doubt_prompt(batch, states)
        asked_ai += len(batch)
        try:
            data = ai.chat_json(_ASK_KIND, system, user)
        except AIError as exc:
            _LOGGER.warning(
                "Agrupación: la IA falló (%s); los dudosos pendientes se "
                "separan en historias nuevas",
                exc,
            )
            for article, _story_id in doubtful[start:]:
                place_rejected_doubt(article)
            break

        results = parse_same_response(data, len(batch))
        for (article, story_id), same in zip(batch, results):
            if same:
                storage.assign_story(conn, article.id, story_id)
                joined += 1
                active_ids.add(story_id)
                add_to_memory(article, story_id)
            else:
                place_rejected_doubt(article)

    retired_ids: list[int] = []
    for story_id in sorted(states):
        story = states[story_id]
        if story.closed or story.count < _MIN_COHERENCE_ARTICLES:
            continue
        coherence = _coherence(story.sum_vector, story.count)
        if coherence < params.mixed_coherence:
            _LOGGER.info(
                "Agrupación: se retira la historia %d con %d miembros "
                "recientes y coherencia %.3f",
                story_id,
                story.count,
                coherence,
            )
            story.closed = True
            retired_ids.append(story_id)
    if retired_ids:
        storage.retire_stories(conn, retired_ids, now)

    closed_ids: list[int] = []
    for story_id in sorted(active_ids):
        story = states.get(story_id)
        if story is None or story.closed or story.count == 0:
            continue
        if story.count < _MIN_COHERENCE_ARTICLES:
            continue
        coherence = _coherence(story.sum_vector, story.count)
        if coherence < params.min_coherence:
            _LOGGER.info(
                "Agrupación: se cierra la historia %d con %d miembros "
                "recientes y coherencia %.3f",
                story_id,
                story.count,
                coherence,
            )
            story.closed = True
            closed_ids.append(story_id)
    if closed_ids:
        storage.close_stories(conn, closed_ids, now)

    merged, merge_asked = _merge_duplicates(
        conn,
        ai,
        params,
        now,
        active_ids=active_ids,
        states=states,
    )
    asked_ai += merge_asked

    return models.ClusterStats(
        new_stories=new_stories,
        joined=joined,
        asked_ai=asked_ai,
        merged=merged,
        retired=len(retired_ids),
    )


def merge_duplicates(
    conn, ai: AIClient, params: ClusterParams, now: datetime
) -> int:
    """Fusiona historias duplicadas confirmadas por la IA."""
    merged, _asked = _merge_duplicates(
        conn, ai, params, now, active_ids=None, states=None
    )
    return merged


def _merge_duplicates(
    conn,
    ai: AIClient,
    params: ClusterParams,
    now: datetime,
    active_ids: set[int] | None,
    states: dict[int, _Story] | None,
) -> tuple[int, int]:
    """Fusiona duplicados y devuelve (fusiones, pares preguntados).

    Con `active_ids`, solo considera pares en los que al menos una historia
    recibió artículos en la pasada; la función pública `merge_duplicates`
    recorre todos los pares abiertos.
    """
    if states is None:
        since = now - timedelta(hours=params.window_hours)
        states = _build_states(storage.recent_members(conn, since))
    open_stories = {
        story_id: story
        for story_id, story in states.items()
        if not story.closed and story.count > 0
    }
    if len(open_stories) < 2:
        return 0, 0
    story_ids = sorted(open_stories)
    stories = [open_stories[story_id] for story_id in story_ids]
    vectors = np.stack([story.vector() for story in stories])
    rejection_times = storage.merge_rejection_times(conn)
    minimum_coherence = params.min_coherence + _MERGE_COHERENCE_MARGIN
    candidates: list[tuple[float, models.StoryRef, models.StoryRef]] = []

    def allowed(story_a: _Story, story_b: _Story) -> bool:
        ref_a = _story_ref(story_a)
        ref_b = _story_ref(story_b)
        if _still_rejected(ref_a, ref_b, rejection_times, now):
            return False
        return _union_coherence(story_a, story_b) >= minimum_coherence

    if active_ids is not None:
        active_positions = [
            index
            for index, story_id in enumerate(story_ids)
            if story_id in active_ids
        ]
        if not active_positions:
            return 0, 0
        similarities = vectors @ vectors[active_positions].T
        seen: set[tuple[int, int]] = set()
        for column, position in enumerate(active_positions):
            story = stories[position]
            scores = similarities[:, column]
            rows = np.nonzero(scores >= params.merge_threshold)[0]
            for row in rows.tolist():
                if row == position:
                    continue
                other = stories[row]
                story_a, story_b = (
                    (other, story) if other.id < story.id else (story, other)
                )
                key = (story_a.id, story_b.id)
                if key in seen:
                    continue
                seen.add(key)
                if not allowed(story_a, story_b):
                    continue
                candidates.append(
                    (
                        float(scores[row]),
                        _story_ref(story_a),
                        _story_ref(story_b),
                    )
                )
    else:
        similarities = vectors @ vectors.T
        rows, cols = np.nonzero(
            np.triu(similarities >= params.merge_threshold, k=1)
        )
        for row, column in zip(rows.tolist(), cols.tolist()):
            story_a, story_b = stories[row], stories[column]
            if story_a.id > story_b.id:
                story_a, story_b = story_b, story_a
            if not allowed(story_a, story_b):
                continue
            candidates.append(
                (
                    float(similarities[row, column]),
                    _story_ref(story_a),
                    _story_ref(story_b),
                )
            )

    candidates.sort(key=lambda item: (-item[0], item[1].id, item[2].id))
    candidates = candidates[:_MAX_MERGE_PAIRS]
    if not candidates:
        return 0, 0

    headlines: dict[int, list[str]] = {}
    for _similarity, story_a, story_b in candidates:
        for ref in (story_a, story_b):
            if ref.id in headlines:
                continue
            story = open_stories[ref.id]
            headlines[ref.id] = _headlines_for(story, story.vector())

    merged = 0
    asked = 0
    rejected_pairs: list[tuple[int, int]] = []
    redirect: dict[int, int] = {}

    def resolve(story_id: int) -> int:
        while story_id in redirect:
            story_id = redirect[story_id]
        return story_id

    for start in range(0, len(candidates), _DOUBT_BATCH):
        batch = candidates[start : start + _DOUBT_BATCH]
        user = (
            "\n".join(
                f"{index}. Historia A: {_story_text(story_a, headlines)} | "
                f"Historia B: {_story_text(story_b, headlines)}"
                for index, (_similarity, story_a, story_b) in enumerate(batch)
            )
            + '\n\nDevuelve {"same": [números de los pares que sí son el mismo hecho]} '
            + "(lista vacía si ninguno)."
        )
        asked += len(batch)
        try:
            data = ai.chat_json(_MERGE_KIND, _MERGE_SYSTEM_PROMPT, user)
        except AIError as exc:
            _LOGGER.warning(
                "Fusión: la IA falló (%s); se reintentará en el siguiente ciclo",
                exc,
            )
            break

        results = parse_same_response(data, len(batch))
        for (_similarity, story_a, story_b), same in zip(batch, results):
            if not same:
                rejected_pairs.append((story_a.id, story_b.id))
                continue
            root_a = resolve(story_a.id)
            root_b = resolve(story_b.id)
            if root_a == root_b:
                continue
            keep_id, drop_id = (
                (root_a, root_b) if root_a < root_b else (root_b, root_a)
            )
            keep = states.get(keep_id)
            drop = states.get(drop_id)
            if keep is None or drop is None:
                continue
            if _union_coherence(keep, drop) < minimum_coherence:
                continue
            try:
                storage.merge_stories(conn, keep_id, drop_id)
            except KeyError:
                _LOGGER.warning(
                    "Fusión: la historia %d o la %d ya no existe; se omite",
                    keep_id,
                    drop_id,
                )
                continue
            for member in drop.members:
                keep.add(member)
            del states[drop_id]
            redirect[drop_id] = keep_id
            merged += 1

    if rejected_pairs:
        candidate_ids = {
            story.id
            for _similarity, story_a, story_b in candidates
            for story in (story_a, story_b)
        }
        placeholders = ",".join("?" for _ in candidate_ids)
        remaining = {
            row["id"]
            for row in conn.execute(
                f"SELECT id FROM stories WHERE id IN ({placeholders})",
                tuple(sorted(candidate_ids)),
            )
        }
        for story_a_id, story_b_id in rejected_pairs:
            if story_a_id in remaining and story_b_id in remaining:
                storage.reject_merge(conn, story_a_id, story_b_id, at=now)
    return merged, asked


def _still_rejected(
    story_a: models.StoryRef,
    story_b: models.StoryRef,
    rejection_times: dict[tuple[int, int], datetime],
    now: datetime | None = None,
) -> bool:
    """El rechazo caduca si las dos historias cambian o si pasa su plazo."""
    rejected_at = rejection_times.get(
        (min(story_a.id, story_b.id), max(story_a.id, story_b.id))
    )
    if rejected_at is None:
        return False
    if now is not None and now - rejected_at >= _MERGE_REJECTION_TTL:
        return False
    return not (
        story_a.updated_at > rejected_at
        and story_b.updated_at > rejected_at
    )
