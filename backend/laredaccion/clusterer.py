"""Agrupación de artículos etiquetados en historias.

Compara cada artículo con los centroides de las historias recientes y, solo en
la franja dudosa, pregunta a DeepSeek si dos titulares cuentan el mismo hecho.
"""

import logging
from collections.abc import Sequence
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
# Titulares de cada historia que ve DeepSeek: con uno solo era demasiado
# estricto y rechazaba duplicados reales (02/12, «Rufián cabizbajo» / «Sin
# fiesta en ERC»).
_HEADLINES_PER_STORY = 6

_SYSTEM_PROMPT = (
    "Decide si cada titular cuenta exactamente el mismo hecho concreto que "
    "la historia: mismo protagonista, mismo lugar y mismo suceso. Compartir "
    "tema general, palabras como asalto, robo o vivienda, o un nombre no "
    "basta. Si los protagonistas son personas distintas, o uno es una "
    "noticia deportiva sobre un partido o una jugada y el otro un suceso, no "
    "es el mismo hecho. Responde solo con JSON con el esquema "
    '{"same": [números de los pares que sí son el mismo hecho]}.'
)

_MERGE_SYSTEM_PROMPT = (
    "Decide si cada par de historias trata de la misma noticia o caso "
    "principal, aunque una sea de seguimiento, reacción o detalle del mismo "
    "suceso. También es la misma noticia si ambas recogen el mismo anuncio, "
    "informe, rueda de prensa o decisión oficial, aunque cada titular "
    "destaque un dato, un aspecto o una parte distinta de ese mismo anuncio "
    "(por ejemplo, un balance y una previsión presentados juntos, o varios "
    "asuntos anunciados a la vez por el mismo organismo). No es la misma si "
    "son noticias distintas del mismo organismo, lugar o tema sin un mismo "
    "anuncio o suceso central (por ejemplo, previsiones del tiempo de "
    "ciudades o días distintos). Responde solo con JSON con el esquema "
    '{"same": [números de los pares que sí son el mismo hecho]}.'
)

# En un ciclo normal solo se revisan pares en los que alguna historia se haya
# actualizado hace poco: las parejas antiguas ya se preguntaron o descartaron.
_MERGE_ACTIVE_WINDOW = timedelta(minutes=15)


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


def cluster_pending(
    conn, ai: AIClient, params: ClusterParams, now: datetime
) -> models.ClusterStats:
    """Asigna los artículos pendientes a historias nuevas o existentes."""
    articles = storage.unclustered(conn, _MAX_ARTICLES)
    since = now - timedelta(hours=params.window_hours)
    stories = storage.recent_stories(conn, since)

    matrix = (
        np.stack([story.centroid for story in stories]) if stories else None
    )
    story_refs = list(stories)
    created: list[int] = []
    doubtful: list[tuple[models.Article, models.StoryRef]] = []
    new_stories = 0
    joined = 0

    for article in articles:
        vector = np.asarray(article.embedding, dtype=np.float32)
        if matrix is not None:
            similarities = matrix @ vector
            best_index = int(np.argmax(similarities))
            decision = decide_for(
                article,
                story_refs[best_index],
                float(similarities[best_index]),
                params,
            )
        else:
            best_index = -1
            decision = "new"

        if decision == "same":
            _assign_article(conn, article, best_index, matrix, story_refs)
            joined += 1
        elif decision == "doubt":
            doubtful.append((article, story_refs[best_index]))
        else:
            placed, matrix = _place_among_created(
                conn, article, matrix, story_refs, created, params
            )
            if placed:
                joined += 1
            else:
                new_stories += 1

    asked_ai = 0
    for start in range(0, len(doubtful), _DOUBT_BATCH):
        batch = doubtful[start : start + _DOUBT_BATCH]
        headlines = storage.story_headlines(
            conn, [story.id for _article, story in batch], _HEADLINES_PER_STORY
        )
        system, user = build_same_prompt(batch, headlines)
        asked_ai += len(batch)
        try:
            data = ai.chat_json(_ASK_KIND, system, user)
        except AIError as exc:
            _LOGGER.warning(
                "Agrupación: la IA falló (%s); los dudosos pendientes se "
                "separan en historias nuevas",
                exc,
            )
            for article, _story in doubtful[start:]:
                placed, matrix = _place_among_created(
                    conn, article, matrix, story_refs, created, params
                )
                if placed:
                    joined += 1
                else:
                    new_stories += 1
            break

        results = parse_same_response(data, len(batch))
        for (article, story), same in zip(batch, results):
            if same:
                index = _find_story_index(story_refs, story.id)
                if index is None:
                    storage.assign_story(conn, article.id, story.id)
                else:
                    _assign_article(
                        conn, article, index, matrix, story_refs
                    )
                joined += 1
            else:
                placed, matrix = _place_among_created(
                    conn, article, matrix, story_refs, created, params
                )
                if placed:
                    joined += 1
                else:
                    new_stories += 1

    merged, merge_asked = _merge_duplicates(conn, ai, params, now)
    asked_ai += merge_asked

    return models.ClusterStats(
        new_stories=new_stories,
        joined=joined,
        asked_ai=asked_ai,
        merged=merged,
    )


def merge_duplicates(
    conn, ai: AIClient, params: ClusterParams, now: datetime
) -> int:
    """Fusiona historias duplicadas confirmadas por la IA."""
    merged, _asked = _merge_duplicates(
        conn, ai, params, now, active_only=False
    )
    return merged


def _merge_duplicates(
    conn,
    ai: AIClient,
    params: ClusterParams,
    now: datetime,
    active_only: bool = True,
) -> tuple[int, int]:
    """Fusiona duplicados y devuelve (fusiones, pares preguntados).

    Con `active_only`, solo considera pares en los que al menos una historia
    se haya actualizado en los últimos minutos; la función pública
    `merge_duplicates` recorre toda la ventana.
    """
    since = now - timedelta(hours=params.window_hours)
    stories = storage.recent_stories(conn, since)
    if len(stories) < 2:
        return 0, 0
    matrix = np.stack([story.centroid for story in stories])
    rejection_times = storage.merge_rejection_times(conn)
    candidates: list[tuple[float, models.StoryRef, models.StoryRef]] = []
    if active_only:
        active_indices = [
            index
            for index, story in enumerate(stories)
            if story.updated_at >= now - _MERGE_ACTIVE_WINDOW
        ]
        if not active_indices:
            return 0, 0
        similarities = matrix @ matrix[active_indices].T
        seen: set[tuple[int, int]] = set()
        for column, index in enumerate(active_indices):
            story = stories[index]
            scores = similarities[:, column]
            rows = np.nonzero(scores >= params.merge_threshold)[0]
            for row in rows.tolist():
                if row == index:
                    continue
                other = stories[row]
                story_a, story_b = (
                    (other, story) if other.id < story.id else (story, other)
                )
                key = (story_a.id, story_b.id)
                if key in seen:
                    continue
                seen.add(key)
                if _still_rejected(story_a, story_b, rejection_times):
                    continue
                candidates.append((float(scores[row]), story_a, story_b))
    else:
        # Miles de historias en la ventana: el producto de matrices evita
        # millones de comparaciones en Python.
        similarities = matrix @ matrix.T
        rows, cols = np.nonzero(
            np.triu(similarities >= params.merge_threshold, k=1)
        )
        for row, col in zip(rows.tolist(), cols.tolist()):
            first, second = stories[row], stories[col]
            story_a, story_b = (
                (first, second) if first.id < second.id else (second, first)
            )
            if _still_rejected(story_a, story_b, rejection_times):
                continue
            candidates.append(
                (float(similarities[row, col]), story_a, story_b)
            )

    candidates.sort(key=lambda item: (-item[0], item[1].id, item[2].id))
    candidates = candidates[:_DOUBT_BATCH]
    if not candidates:
        return 0, 0

    headlines = storage.story_headlines(
        conn,
        [story.id for _sim, a, b in candidates for story in (a, b)],
        _HEADLINES_PER_STORY,
    )
    user = (
        "\n".join(
            f"{index}. Historia A: {_story_text(story_a, headlines)} | "
            f"Historia B: {_story_text(story_b, headlines)}"
            for index, (_similarity, story_a, story_b) in enumerate(candidates)
        )
        + '\n\nDevuelve {"same": [números de los pares que sí son el mismo hecho]} '
        + "(lista vacía si ninguno)."
    )
    try:
        data = ai.chat_json(_MERGE_KIND, _MERGE_SYSTEM_PROMPT, user)
    except AIError as exc:
        _LOGGER.warning(
            "Fusión: la IA falló (%s); se reintentará en el siguiente ciclo",
            exc,
        )
        return 0, len(candidates)

    results = parse_same_response(data, len(candidates))
    # Un par puede encadenarse con otro (A~B y B~C aunque C no se haya
    # emparejado directamente con A): se fusionan componentes completos.
    parents: dict[int, int] = {}

    def find(story_id: int) -> int:
        parent = parents.setdefault(story_id, story_id)
        if parent != story_id:
            parent = find(parent)
            parents[story_id] = parent
        return parent

    def union(first: int, second: int) -> None:
        root_first, root_second = find(first), find(second)
        if root_first != root_second:
            parents[max(root_first, root_second)] = min(
                root_first, root_second
            )

    for (_similarity, story_a, story_b), same in zip(candidates, results):
        if same:
            union(story_a.id, story_b.id)
    groups: dict[int, list[int]] = {}
    for story_id in list(parents):
        groups.setdefault(find(story_id), []).append(story_id)

    merged = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        live = [
            story_id
            for story_id in sorted(members)
            if conn.execute(
                "SELECT 1 FROM stories WHERE id = ?", (story_id,)
            ).fetchone()
        ]
        if len(live) < 2:
            continue
        keep_id = live[0]
        for drop_id in live[1:]:
            try:
                storage.merge_stories(conn, keep_id, drop_id)
            except KeyError:
                continue
            merged += 1

    candidate_ids = {
        story.id for _sim, story_a, story_b in candidates
        for story in (story_a, story_b)
    }
    remaining = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM stories WHERE id IN ("
            + ",".join("?" * len(candidate_ids))
            + ")",
            sorted(candidate_ids),
        )
    }
    for (_similarity, story_a, story_b), same in zip(candidates, results):
        if (
            not same
            and story_a.id in remaining
            and story_b.id in remaining
        ):
            storage.reject_merge(conn, story_a.id, story_b.id, at=now)
    return merged, len(candidates)


def _still_rejected(
    story_a: models.StoryRef,
    story_b: models.StoryRef,
    rejection_times: dict[tuple[int, int], datetime],
) -> bool:
    """El rechazo solo caduca si las dos historias han cambiado después."""
    rejected_at = rejection_times.get(
        (min(story_a.id, story_b.id), max(story_a.id, story_b.id))
    )
    if rejected_at is None:
        return False
    return not (
        story_a.updated_at > rejected_at
        and story_b.updated_at > rejected_at
    )


def _place_among_created(
    conn,
    article: models.Article,
    matrix: np.ndarray | None,
    story_refs: list[models.StoryRef],
    created: list[int],
    params: ClusterParams,
) -> tuple[bool, np.ndarray | None]:
    """Coloca un artículo entre las historias creadas en esta pasada."""
    vector = np.asarray(article.embedding, dtype=np.float32)
    if created and matrix is not None:
        similarities = matrix[np.asarray(created, dtype=np.intp)] @ vector
        best_position = int(np.argmax(similarities))
        index = created[best_position]
        candidate = story_refs[index]
        if (
            decide_for(
                article,
                candidate,
                float(similarities[best_position]),
                params,
            )
            == "same"
        ):
            _assign_article(conn, article, index, matrix, story_refs)
            return True, matrix

    story_id = storage.create_story(conn, article)
    matrix = _append_centroid(matrix, vector)
    story_refs.append(
        models.StoryRef(
            id=story_id,
            title=article.title,
            centroid=vector,
            updated_at=article.first_seen,
            topic=article.topic,
        )
    )
    created.append(len(story_refs) - 1)
    return False, matrix


def _assign_article(
    conn,
    article: models.Article,
    index: int,
    matrix: np.ndarray,
    story_refs: list[models.StoryRef],
) -> None:
    """Asigna el artículo y actualiza el centroide en memoria."""
    story = story_refs[index]
    storage.assign_story(conn, article.id, story.id)
    vector = np.asarray(article.embedding, dtype=np.float32)
    _replace_centroid(matrix, story_refs, index, vector, article)


def _find_story_index(
    story_refs: list[models.StoryRef], story_id: int
) -> int | None:
    """Índice de una historia en la matriz en memoria."""
    for index, story in enumerate(story_refs):
        if story.id == story_id:
            return index
    return None


def _append_centroid(
    matrix: np.ndarray | None, vector: np.ndarray
) -> np.ndarray:
    """Añade una fila a la matriz de centroides."""
    row = vector.reshape(1, -1)
    if matrix is None:
        return row
    return np.vstack([matrix, row])


def _replace_centroid(
    matrix: np.ndarray,
    story_refs: list[models.StoryRef],
    index: int,
    vector: np.ndarray,
    article: models.Article,
) -> None:
    """Actualiza en memoria el centroide y la referencia de una historia."""
    story = story_refs[index]
    merged = (story.centroid + vector) / 2.0
    norm = float(np.linalg.norm(merged))
    if norm > 0:
        merged = merged / norm
    matrix[index] = merged
    story_refs[index] = models.StoryRef(
        id=story.id,
        title=story.title,
        centroid=merged,
        updated_at=max(story.updated_at, article.first_seen),
        topic=story.topic,
    )
