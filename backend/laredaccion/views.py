"""Vistas personalizadas: creación y emparejamiento de artículos.

Cada vista se representa con un embedding. Los artículos claramente dentro o
fuera de la franja se deciden por coseno; solo los dudosos se confirman con
DeepSeek, por lotes, y lo confirmado se guarda para no volver a preguntarlo.
"""

import logging
from collections.abc import Sequence
from datetime import datetime

import numpy as np

from . import models, userdata
from .ai_client import AIClient, AIError
from .config import ViewParams

_ASK_KIND = "view_match"
_EMBED_KIND = "view_embed"

_SYSTEM_PROMPT = (
    "Eres un editor que clasifica titulares en una sección. Un titular encaja "
    "solo si trata de lo descrito y cumple todas sus condiciones (tema, lugar, "
    "personas); no basta con que comparta palabras o lo mencione de pasada."
)

_LOGGER = logging.getLogger(__name__)


def build_match_prompt(
    view: models.View, articles: Sequence[models.Article]
) -> tuple[str, str]:
    """Devuelve el mensaje de sistema y el de usuario para emparejar."""
    lines = []
    for index, article in enumerate(articles):
        line = f"{index}. {article.title}"
        if article.summary:
            line += f" — {article.summary[:200]}"
        lines.append(line)
    user = (
        f"Sección: {view.name} — {view.description}\n\n"
        + "\n".join(lines)
        + '\n\nDevuelve {"match": [números de los titulares que encajan]} '
        + "(lista vacía si ninguno)."
    )
    return _SYSTEM_PROMPT, user


def parse_match_response(data: dict, n: int) -> list[bool]:
    """Convierte la lista de índices que encajan en n booleanos.

    Se piden índices y no un booleano por posición porque el modelo se
    descuadraba con lotes largos. Índices fuera de rango o no enteros se ignoran.
    """
    result = [False] * n
    values = data.get("match") if isinstance(data, dict) else None
    if not isinstance(values, list):
        return result
    for value in values:
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < n:
            result[value] = True
    return result


def create_view(
    conn,
    ai: AIClient,
    user_id: int,
    name: str,
    description: str,
    params: ViewParams,
    since: datetime,
) -> models.View:
    """Crea la vista, calcula su embedding y empareja lo ya publicado."""
    effective_description = description if description.strip() else name
    embedding = ai.embed(
        _EMBED_KIND,
        [f"{models.QUERY_EMBED_INSTRUCTION}{name}. {effective_description}"],
    )[0]
    view = userdata.create_view(
        conn, user_id, name, effective_description, embedding
    )
    match_view(conn, ai, view, params, since)
    return view


def match_view(
    conn,
    ai: AIClient,
    view: models.View,
    params: ViewParams,
    since: datetime,
) -> int:
    """Decide qué artículos sin decidir encajan; devuelve cuántos encajan."""
    articles = userdata.undecided_articles(conn, view.id, since)
    if not articles:
        return 0

    decided: list[tuple[int, bool]] = []
    doubtful: list[models.Article] = []
    for article in articles:
        similarity = _cosine(article.embedding, view.embedding)
        if similarity >= params.accept_threshold:
            decided.append((article.id, True))
        elif similarity < params.candidate_threshold:
            decided.append((article.id, False))
        else:
            doubtful.append(article)

    matched = sum(1 for _article_id, match in decided if match)
    if decided:
        userdata.save_view_matches(conn, view.id, decided)

    for start in range(0, len(doubtful), params.batch_size):
        batch = doubtful[start : start + params.batch_size]
        system, user = build_match_prompt(view, batch)
        try:
            data = ai.chat_json(_ASK_KIND, system, user)
        except AIError as exc:
            _LOGGER.warning(
                "Vista '%s': la IA falló (%s); los artículos dudosos se "
                "reintentarán en el próximo ciclo",
                view.name,
                exc,
            )
            break

        results = parse_match_response(data, len(batch))
        userdata.save_view_matches(
            conn,
            view.id,
            [
                (article.id, match)
                for article, match in zip(batch, results)
            ],
        )
        matched += sum(1 for match in results if match)

    return matched


def match_new(
    conn, ai: AIClient, params: ViewParams, since: datetime
) -> int:
    """Empareja los artículos nuevos con todas las vistas; devuelve la suma."""
    matched = 0
    for view in userdata.list_views(conn, None):
        matched += match_view(conn, ai, view, params, since)
    return matched


def _cosine(left: np.ndarray | None, right: np.ndarray | None) -> float:
    """Coseno entre dos vectores; 0.0 si alguno falta o es nulo."""
    if left is None or right is None:
        return 0.0
    a = np.asarray(left, dtype=np.float32)
    b = np.asarray(right, dtype=np.float32)
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denominator == 0.0:
        return 0.0
    return float(np.dot(a, b) / denominator)
