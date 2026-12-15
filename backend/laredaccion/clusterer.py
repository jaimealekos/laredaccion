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
    "suceso. Mismo protagonista y mismo suceso central basta. No es la misma "
    "si son dos sucesos distintos que solo comparten un nombre o un tema. "
    "Responde solo con JSON con el esquema "
    '{"same": [números de los pares que sí son el mismo hecho]}.'
)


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
    merged, _asked = _merge_duplicates(conn, ai, params, now)
    return merged


def _merge_duplicates(
    conn, ai: AIClient, params: ClusterParams, now: datetime
) -> tuple[int, int]:
    """Fusiona duplicados y devuelve (fusiones, pares preguntados)."""
    since = now - timedelta(hours=params.window_hours)
    stories = storage.recent_stories(conn, since)
    rejected = storage.merge_rejections(conn)

    candidates: list[tuple[float, models.StoryRef, models.StoryRef]] = []
    if len(stories) > 1:
        # Miles de historias en la ventana: el producto de matrices evita
        # millones de comparaciones en Python.
        matrix = np.stack([story.centroid for story in stories])
        similarities = matrix @ matrix.T
        rows, cols = np.nonzero(
            np.triu(similarities >= params.merge_threshold, k=1)
        )
        for row, col in zip(rows.tolist(), cols.tolist()):
            first, second = stories[row], stories[col]
            story_a, story_b = (
                (first, second) if first.id < second.id else (second, first)
            )
            if (story_a.id, story_b.id) in rejected:
                continue
            candidates.append(
                (float(similarities[row, col]), story_a, story_b)
            )

    candidates.sort(key=lambda item: item[0], reverse=True)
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
        data = ai.chat_json(_ASK_KIND, _MERGE_SYSTEM_PROMPT, user)
    except AIError as exc:
        _LOGGER.warning(
            "Fusión: la IA falló (%s); se reintentará en el siguiente ciclo",
            exc,
        )
        return 0, len(candidates)

    results = parse_same_response(data, len(candidates))
    alive = {story.id for story in stories}
    merged = 0
    for (_similarity, story_a, story_b), same in zip(candidates, results):
        if story_a.id not in alive or story_b.id not in alive:
            continue
        if same:
            # Otra pasada pudo borrar una de las dos historias desde que se
            # leyeron: se comprueba antes de fusionar y se salta si falta.
            existing = {
                row["id"]
                for row in conn.execute(
                    "SELECT id FROM stories WHERE id IN (?, ?)",
                    (story_a.id, story_b.id),
                )
            }
            for story_id in (story_a.id, story_b.id):
                if story_id not in existing:
                    alive.discard(story_id)
            if story_a.id not in existing or story_b.id not in existing:
                continue
            try:
                storage.merge_stories(conn, story_a.id, story_b.id)
            except KeyError:
                alive.discard(story_b.id)
                continue
            alive.discard(story_b.id)
            merged += 1
        else:
            storage.reject_merge(conn, story_a.id, story_b.id)
    return merged, len(candidates)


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
