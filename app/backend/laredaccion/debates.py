"""Debates de opinión: agrupa columnas, deduce posturas y arma la página.

El agrupado y la postura los propone la IA, pero el código comprueba índices y
citas literales. Las correcciones a mano (`manual = 1`) mandan siempre.
"""

import logging
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone

from . import models, opinion_kinds, serialize, storage, summaries
from .config import Settings

_LOGGER = logging.getLogger(__name__)

GROUP_PROMPT = (
    "Eres el jefe de Opinión de un diario español. Recibes una lista numerada "
    "de textos: [medio] firma: titular. Agrúpalos por el asunto concreto de "
    "actualidad que discuten, no por secciones. Un asunto es un hecho o una "
    "decisión («El indulto a García Ortiz»), nunca un cajón («Política», "
    "«Deportes», «Sánchez»). Cada texto va como mucho en un asunto; si no "
    "encaja claramente, déjalo fuera. Solo asuntos con 3 textos o más; como "
    "mucho 8, los que más medios reúnan. El nombre del asunto: de 2 a 5 "
    "palabras, neutral, sin adjetivos ni opinión. Además: «editorials», los "
    "editoriales, es decir, los textos sin autor que dan la postura del "
    "periódico; «cartoons», las viñetas de humor gráfico dibujadas; «news», "
    "los que no son opinión sino noticias, resultados, consejos o crónicas de "
    "lo que dijo alguien en la tele. Responde solo con este JSON: "
    '{"topics":[{"name":"...","columns":[1,2]}],"editorials":[],'
    '"cartoons":[],"news":[]}'
)

STANCE_PROMPT = (
    "Eres el jefe de Opinión de un diario español y tienes que ser "
    "escrupulosamente neutral. Recibes columnas sobre un mismo asunto: "
    "número, [medio] firma: titular — entradilla. Decide si comparten una "
    "pregunta de sí o no sobre una decisión o un hecho concreto en la que "
    "haya columnistas en los dos lados. La pregunta: de 4 a 10 palabras, "
    "concreta, neutral, que se entienda sola, y que responder «sí» sea estar "
    "a favor de la decisión. Si no hay una pregunta clara, o si solo se opina "
    "de un lado, «question» es null. Clasifica cada columna según lo que su "
    "titular y su entradilla dejan claro, no según el medio ni la firma: "
    "«yes», «no», «unclear» (matiza, critica a ambos, habla de otra cosa del "
    "mismo asunto o no se puede saber). Ante la menor duda, «unclear»: "
    "atribuir a alguien una postura que no tiene es un error grave. "
    "«yes_label» y «no_label»: de 1 a 3 palabras («A favor», «En contra»). En «yes» y «no», cada columna va "
    "con «quote»: las palabras literales, copiadas de su titular o su "
    "entradilla, que demuestran esa postura. Si no puedes copiar una cita que "
    "por sí sola la demuestre, va en «unclear». Describir el hecho, elogiar o "
    "criticar a una persona o contar lo que dijo otro no es una postura. "
    "Responde solo con este JSON: "
    '{"question":"..."|null,"yes_label":"...",'
    '"no_label":"...","yes":[{"n":1,"quote":"..."}],'
    '"no":[{"n":2,"quote":"..."}]}'
)

VERIFY_PROMPT = (
    "Eres verificador de datos de un diario y tu trabajo es encontrar errores. "
    "Recibes una pregunta de sí o no y una lista numerada de columnas de "
    "opinión: [medio] firma: titular — entradilla. Para cada columna decide "
    "qué contesta SU AUTOR a esa pregunta exacta: «yes» o «no», solo si el "
    "titular o la entradilla lo dejan claro a cualquier lector; «unclear» si "
    "matiza, si aprueba una parte y rechaza otra, si ironiza y no se sabe "
    "hacia dónde, si hace una pregunta, si informa de lo que dijo otro, si "
    "critica o elogia a una persona sin valorar la decisión o si habla de "
    "otra cosa. No uses lo que sepas del medio ni de la firma. Ante la duda, "
    "«unclear». Responde solo con este JSON: "
    '{"answers":[{"n":1,"why":"menos de 12 palabras",'
    '"stance":"yes|no|unclear"}]}'
)

_DOMAIN_RE = re.compile(
    r"(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?"
)
_TRAILING_DOT = re.compile(r"\s+\.$")
_QUESTION_RE = re.compile(r"¿[^?]*\?")
_STALE_DAYS = 7
# Lecturas de comprobación: una postura vale si todas coinciden con la primera.
_VERIFY_READS = 2
_STANCE_VALUES = ("yes", "no", "unclear")


class DebatesError(ValueError):
    """Error de los debates de opinión, con mensaje para el administrador."""

    def __init__(self, message: str, *, not_found: bool = False) -> None:
        super().__init__(message)
        self.not_found = not_found


# --- utilidades -----------------------------------------------------------


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


def _clean_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text or None


def clean_author(author: object, source_name: object) -> str | None:
    """Firma utilizable para mostrar, o `None` si no sirve."""
    text = str(author or "").strip()
    if not text:
        return None
    text = _TRAILING_DOT.sub("", text).strip()
    if not text:
        return None
    normalized = opinion_kinds.normalize(text)
    if not normalized:
        return None
    if normalized == opinion_kinds.normalize(source_name or ""):
        return None
    if "@" in text:
        return None
    if _DOMAIN_RE.fullmatch(text.casefold()):
        return None
    if normalized == "autor generico":
        return None
    if normalized.startswith("redaccion"):
        return None
    if normalized.startswith("editorial"):
        return None
    return text


def _quote_text(value: object) -> str:
    return opinion_kinds.normalize(value)


def valid_quote(quote: object, title: object, summary: object) -> bool:
    """¿La cita tiene dos palabras o más y aparece en el titular o entradilla?

    Lo que va entre interrogaciones no cuenta: preguntar no es tomar postura.
    """
    if not isinstance(quote, str):
        return False
    normalized = _quote_text(quote)
    if len(normalized.split()) < 2:
        return False
    for text in (title, summary):
        haystack = _quote_text(_QUESTION_RE.sub(" | ", str(text or "")))
        if not haystack:
            continue
        if f" {normalized} " in f" {haystack} ":
            return True
    return False


def _candidate_key(pair) -> tuple:
    article, position = pair
    return (
        position is None,
        position if position is not None else 0,
        -article.first_seen.timestamp(),
        -article.id,
    )


def _title_key(article) -> str:
    return opinion_kinds.normalize(article.title)


def _candidates(conn, settings: Settings, now: datetime) -> list[tuple]:
    """Candidatas de la ventana: opinión, sin viñetas ni títulos repetidos."""
    since = now - timedelta(hours=settings.opinion_window_hours)
    raw = storage.opinion_candidates(conn, since)
    cartoonists = settings.debates.cartoonists
    items = [
        (article, position)
        for article, position in raw
        if models.is_opinion(article)
        and not opinion_kinds.is_cartoon(article, cartoonists)
    ]
    items.sort(key=_candidate_key)
    seen_titles: set[tuple[str, str]] = set()
    deduped: list[tuple] = []
    for article, position in items:
        key = (article.source_id, _title_key(article))
        if key in seen_titles:
            continue
        seen_titles.add(key)
        deduped.append((article, position))
    return deduped


def _limit_candidates(
    items: Sequence[tuple], per_source: int, max_columns: int
) -> list[tuple]:
    counts: dict[str, int] = {}
    selected: list[tuple] = []
    for pair in items:
        source_id = pair[0].source_id
        if counts.get(source_id, 0) >= per_source:
            continue
        counts[source_id] = counts.get(source_id, 0) + 1
        selected.append(pair)
        if len(selected) >= max_columns:
            break
    return selected


def _valid_index(value: object, count: int) -> int | None:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < 1
        or value > count
    ):
        return None
    return value


def _parse_groups(data: object, count: int) -> tuple[list[dict], set[int]]:
    groups: list[dict] = []
    seen: set[int] = set()
    if not isinstance(data, Mapping):
        return groups, set()
    raw_topics = data.get("topics")
    if isinstance(raw_topics, list):
        for topic in raw_topics:
            if not isinstance(topic, Mapping):
                continue
            name = _clean_text(topic.get("name"))
            raw_columns = topic.get("columns")
            if not name or not isinstance(raw_columns, list):
                continue
            columns: list[int] = []
            for value in raw_columns:
                index = _valid_index(value, count)
                if index is None or index in seen:
                    continue
                seen.add(index)
                columns.append(index)
            if columns:
                groups.append({"name": name, "indices": columns})
    news: set[int] = set()
    raw_news = data.get("news")
    if isinstance(raw_news, list):
        for value in raw_news:
            index = _valid_index(value, count)
            if index is not None:
                news.add(index)
    news -= seen
    return groups, news


def _group_prompt(columns: Sequence[tuple], names: Mapping[str, str]) -> str:
    lines: list[str] = []
    for index, (article, _position) in enumerate(columns, start=1):
        source_name = names.get(article.source_id, article.source_id)
        author = str(article.author or "").strip()
        lines.append(f"{index}. [{source_name}] {author}: {article.title}")
    return "\n".join(lines)


def _column_lines(articles: Sequence, names: Mapping[str, str]) -> list[str]:
    lines: list[str] = []
    for index, article in enumerate(articles, start=1):
        source_name = names.get(article.source_id, article.source_id)
        author = str(article.author or "").strip()
        line = f"{index}. [{source_name}] {author}: {article.title}"
        summary = summaries.display_summary(article.summary) or ""
        if summary:
            line += f" — {summary[:260]}"
        lines.append(line)
    return lines


def _stance_prompt(
    topic_name: str,
    articles: Sequence,
    names: Mapping[str, str],
    fixed_question: str | None,
) -> str:
    lines = [f"Asunto: {topic_name}"]
    if fixed_question:
        lines.append(f"Pregunta ya fijada, no la cambies: {fixed_question}")
    return "\n".join([*lines, *_column_lines(articles, names)])


def _qualifies(
    question: object,
    columns: Sequence[tuple],
    settings: Settings,
) -> bool:
    """¿Cumple las reglas de barra de posturas?"""
    if not isinstance(question, str) or not question.strip():
        return False
    rules = settings.debates
    if len(columns) < rules.min_columns:
        return False
    sources = {article.source_id for article, _stance in columns}
    if len(sources) < rules.min_sources:
        return False
    yes = [
        article
        for article, stance in columns
        if stance == "yes"
    ]
    no = [
        article
        for article, stance in columns
        if stance == "no"
    ]
    if len(yes) < 2 or len(no) < 2:
        return False
    if len({article.source_id for article in yes}) < 2:
        return False
    if len({article.source_id for article in no}) < 2:
        return False
    if len(yes) + len(no) < rules.min_clear_ratio * len(columns):
        return False
    return True


def _state_row(conn) -> dict | None:
    row = conn.execute(
        "SELECT tried_at, updated_at FROM opinion_state WHERE id = 1"
    ).fetchone()
    return dict(row) if row is not None else None


def _mark_tried(conn, now: datetime) -> None:
    with conn:
        conn.execute(
            """
            INSERT INTO opinion_state (id, tried_at, updated_at)
            VALUES (1, ?, NULL)
            ON CONFLICT(id) DO UPDATE SET tried_at = excluded.tried_at
            """,
            (_iso(now),),
        )


def _existing_topics(conn) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, name, question, yes_label, no_label, hidden,
               active, created_at, updated_at
        FROM opinion_topics
        ORDER BY id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def _existing_columns(conn) -> dict[int, dict]:
    rows = conn.execute(
        "SELECT article_id, topic_id, stance, manual, is_news FROM opinion_columns"
    ).fetchall()
    return {row["article_id"]: dict(row) for row in rows}


def _match_groups(
    groups: Sequence[dict],
    topics: Sequence[dict],
    topic_columns: Mapping[int, set[int]],
    sent_articles: Sequence,
) -> dict[int, int]:
    sent_ids = {article.id for article in sent_articles}
    group_sets = [
        {sent_articles[index - 1].id for index in group["indices"]}
        for group in groups
    ]
    pairs: list[tuple[float, int, int, int]] = []
    for group_index, group_set in enumerate(group_sets):
        for topic in topics:
            topic_set = {
                article_id
                for article_id in topic_columns.get(topic["id"], set())
                if article_id in sent_ids
            }
            if not group_set or not topic_set:
                continue
            shared = len(group_set & topic_set)
            ratio = shared / min(len(group_set), len(topic_set))
            if ratio >= 0.5:
                pairs.append((-ratio, -shared, group_index, topic["id"]))
    pairs.sort()
    matches: dict[int, int] = {}
    used: set[int] = set()
    for _ratio, _shared, group_index, topic_id in pairs:
        if group_index in matches or topic_id in used:
            continue
        matches[group_index] = topic_id
        used.add(topic_id)
    return matches


def _quoted_articles(raw: object, sent: Sequence) -> set[int]:
    """Artículos de una lista de la IA cuya cita aparece de verdad en ellos."""
    quoted: set[int] = set()
    if not isinstance(raw, list):
        return quoted
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        index = _valid_index(item.get("n"), len(sent))
        if index is None:
            continue
        article = sent[index - 1]
        if valid_quote(item.get("quote"), article.title, article.summary):
            quoted.add(article.id)
    return quoted


def _validated_stances(answer: object, sent: Sequence) -> dict[int, str]:
    """Postura por artículo; sin cita, o en los dos lados a la vez, `unclear`."""
    stances = {article.id: "unclear" for article in sent}
    if not isinstance(answer, Mapping):
        return stances
    yes = _quoted_articles(answer.get("yes"), sent)
    no = _quoted_articles(answer.get("no"), sent)
    stances.update({article_id: "yes" for article_id in yes - no})
    stances.update({article_id: "no" for article_id in no - yes})
    return stances


def _verified_stances(
    ai,
    question: str | None,
    stances: Mapping[int, str],
    sent: Sequence,
    names: Mapping[str, str],
) -> dict[int, str]:
    """Deja `unclear` toda postura que no confirmen las lecturas independientes.

    La IA relee solo las columnas con postura, sin saber cuál se les dio.
    """
    claimed = [article for article in sent if stances[article.id] != "unclear"]
    verified = dict.fromkeys(stances, "unclear")
    if not question or not claimed:
        return verified
    lines = [f"Pregunta: {question}", *_column_lines(claimed, names)]
    confirmed = {article.id for article in claimed}
    for _ in range(_VERIFY_READS):
        answer = ai.chat_json("debates", VERIFY_PROMPT, "\n".join(lines))
        raw = answer.get("answers") if isinstance(answer, Mapping) else None
        if not isinstance(raw, list):
            raise ValueError("la comprobación llegó sin «answers»")
        read: dict[int, set] = {}
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            index = _valid_index(item.get("n"), len(claimed))
            if index is not None:
                read.setdefault(claimed[index - 1].id, set()).add(
                    str(item.get("stance"))
                )
        confirmed = {
            article_id
            for article_id in confirmed
            if read.get(article_id) == {stances[article_id]}
        }
    verified.update({article_id: stances[article_id] for article_id in confirmed})
    return verified


def refresh(conn, ai, settings: Settings, now: datetime) -> bool:
    """Actualiza temas y posturas; `True` si cambió algo visible."""
    if ai is None or getattr(ai, "ready", True) is False:
        return False
    rules = settings.debates
    all_candidates = _candidates(conn, settings, now)
    selected = _limit_candidates(
        all_candidates, rules.per_source, rules.max_columns
    )
    if not selected:
        return False

    state = _state_row(conn)
    last = _parse_dt(state["tried_at"]) if state is not None else None
    if last is not None:
        elapsed = now - last
        if elapsed < timedelta(minutes=rules.every_min):
            return False
    existing_columns = _existing_columns(conn)
    new_count = sum(
        1
        for article, _position in selected
        if article.id not in existing_columns
    )
    if last is not None:
        elapsed = now - last
        if new_count < rules.min_new and elapsed < timedelta(hours=6):
            return False

    _mark_tried(conn, now)

    names = {
        source.id: source.name
        for source in storage.list_sources(conn, include_removed=True)
    }
    sent = selected
    sent_articles = [article for article, _position in sent]
    group_user = _group_prompt(sent, names)
    try:
        data = ai.chat_json("debates", GROUP_PROMPT, group_user)
        groups, news = _parse_groups(data, len(sent))
        if any(len(group["indices"]) > len(sent) / 2 for group in groups):
            data = ai.chat_json("debates", GROUP_PROMPT, group_user)
            groups, news = _parse_groups(data, len(sent))
            groups = [
                group
                for group in groups
                if len(group["indices"]) <= len(sent) / 2
            ]
    except Exception as exc:
        _LOGGER.warning(
            "Debates: falló la IA al agrupar (%s); se conserva lo último bueno",
            exc,
        )
        return False

    if not groups:
        _LOGGER.warning(
            "Debates: la IA no devolvió ningún tema válido; "
            "se conserva lo último bueno"
        )
        return False

    topics = _existing_topics(conn)
    topics_by_id = {topic["id"]: topic for topic in topics}
    topic_columns: dict[int, set[int]] = {}
    for article_id, row in existing_columns.items():
        if row["topic_id"] is not None:
            topic_columns.setdefault(row["topic_id"], set()).add(article_id)
    matches = _match_groups(groups, topics, topic_columns, sent_articles)

    articles_by_id = {article.id: article for article, _ in all_candidates}
    topic_updates: dict[int, dict] = {}
    stance_updates: dict[int, str] = {}
    for group_index, group in enumerate(groups):
        group_articles = [
            sent_articles[index - 1] for index in group["indices"]
        ]
        distinct_sources = {article.source_id for article in group_articles}
        if (
            len(group_articles) < rules.min_columns
            or len(distinct_sources) < rules.min_sources
        ):
            continue
        matched_id = matches.get(group_index)
        topic = topics_by_id.get(matched_id) if matched_id is not None else None
        topic_name = topic["name"] if topic is not None else group["name"]
        old_question = topic["question"] if topic is not None else None
        hidden = bool(topic["hidden"]) if topic is not None else False
        # Una postura solo vale para la pregunta del tema en que se asignó.
        previous = {
            article.id: existing_columns[article.id]
            for article in group_articles
            if matched_id is not None
            and existing_columns.get(article.id, {}).get("topic_id") == matched_id
        }
        # Se mira lo ya guardado del tema: las columnas nuevas no cuentan.
        stored = [
            (articles_by_id[article_id], existing_columns[article_id])
            for article_id in topic_columns.get(matched_id, set())
            if article_id in articles_by_id
        ]
        manual_any = any(row["manual"] for _article, row in stored)
        had_bar = _qualifies(
            old_question,
            [(article, row["stance"]) for article, row in stored],
            settings,
        )
        fixed_question = (
            old_question
            if old_question and (had_bar or manual_any or hidden)
            else None
        )
        if fixed_question:
            to_send = [
                article
                for article in group_articles
                if previous.get(article.id, {}).get("stance") is None
                and not previous.get(article.id, {}).get("manual")
            ]
        else:
            to_send = [
                article
                for article in group_articles
                if not previous.get(article.id, {}).get("manual")
            ]
        if not to_send:
            continue
        user = _stance_prompt(
            topic_name, to_send, names, fixed_question
        )
        try:
            answer = ai.chat_json("debates", STANCE_PROMPT, user)
        except Exception as exc:
            _LOGGER.warning(
                "Debates: falló la postura de «%s» (%s); se conserva el resto",
                topic_name,
                exc,
            )
            continue
        if not isinstance(answer, Mapping) or not {"yes", "no"} <= set(answer):
            _LOGGER.warning(
                "Debates: respuesta sin posturas para «%s»; se conserva lo anterior",
                topic_name,
            )
            continue
        try:
            verified = _verified_stances(
                ai,
                fixed_question or _clean_text(answer.get("question")),
                _validated_stances(answer, to_send),
                to_send,
                names,
            )
        except Exception as exc:
            _LOGGER.warning(
                "Debates: falló la comprobación de «%s» (%s); se conserva lo anterior",
                topic_name,
                exc,
            )
            continue
        stance_updates.update(verified)
        if not fixed_question:
            topic_updates[group_index] = {
                key: _clean_text(answer.get(key))
                for key in ("question", "yes_label", "no_label")
            }

    return _save(
        conn,
        now,
        groups,
        matches,
        news,
        topics,
        topics_by_id,
        topic_updates,
        stance_updates,
        sent_articles,
    )


def _drop_overtaken(
    conn,
    groups: Sequence[dict],
    matches: Mapping[int, int],
    topics_by_id: Mapping[int, dict],
    topic_updates: Mapping[int, dict],
    stance_updates: Mapping[int, str],
    sent_articles: Sequence,
) -> tuple[dict[int, dict], dict[int, str]]:
    """Quita los cambios de pregunta de temas tocados a mano mientras tanto."""
    topics = dict(topic_updates)
    stances = dict(stance_updates)
    for group_index, update in topic_updates.items():
        topic_id = matches.get(group_index)
        if topic_id is None:
            continue
        old_question = topics_by_id[topic_id]["question"]
        if old_question is None or old_question == update["question"]:
            continue
        touched = conn.execute(
            """
            SELECT 1 FROM opinion_topics t
            WHERE t.id = ? AND (t.hidden = 1 OR EXISTS (
              SELECT 1 FROM opinion_columns c
              WHERE c.topic_id = t.id AND c.manual = 1))
            """,
            (topic_id,),
        ).fetchone()
        if touched is None:
            continue
        del topics[group_index]
        for index in groups[group_index]["indices"]:
            stances.pop(sent_articles[index - 1].id, None)
    return topics, stances


def _save(
    conn,
    now: datetime,
    groups: Sequence[dict],
    matches: Mapping[int, int],
    news: set[int],
    topics: Sequence[dict],
    topics_by_id: Mapping[int, dict],
    topic_updates: Mapping[int, dict],
    stance_updates: Mapping[int, str],
    sent_articles: Sequence,
) -> bool:
    changed = False
    now_text = _iso(now)
    matched_ids = set(matches.values())
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        # Se relee: el administrador pudo corregir algo mientras contestaba la IA.
        topic_updates, stance_updates = _drop_overtaken(
            conn, groups, matches, topics_by_id, topic_updates,
            stance_updates, sent_articles,
        )
        for topic in topics:
            topic_id = topic["id"]
            if topic_id in matched_ids:
                if not topic["active"]:
                    conn.execute(
                        "UPDATE opinion_topics SET active = 1, updated_at = ? "
                        "WHERE id = ?",
                        (now_text, topic_id),
                    )
                    changed = True
            elif topic["active"]:
                conn.execute(
                    "UPDATE opinion_topics SET active = 0, updated_at = ? "
                    "WHERE id = ?",
                    (now_text, topic_id),
                )
                changed = True

        group_topic_ids: dict[int, int] = {}
        for group_index, group in enumerate(groups):
            matched_id = matches.get(group_index)
            update = topic_updates.get(group_index, {})
            if matched_id is not None:
                group_topic_ids[group_index] = matched_id
                if update:
                    topic = topics_by_id[matched_id]
                    if any(topic.get(key) != update.get(key) for key in update):
                        conn.execute(
                            """
                            UPDATE opinion_topics SET
                              question = ?, yes_label = ?,
                              no_label = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                update["question"],
                                update["yes_label"],
                                update["no_label"],
                                now_text,
                                matched_id,
                            ),
                        )
                        if topic["question"] != update["question"]:
                            # Las posturas respondían a la pregunta anterior.
                            conn.execute(
                                "UPDATE opinion_columns SET stance = NULL "
                                "WHERE topic_id = ?",
                                (matched_id,),
                            )
                        changed = True
            else:
                query = """
                    INSERT INTO opinion_topics
                      (name, question, yes_label, no_label, hidden,
                       active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 0, 1, ?, ?)
                """
                cursor = conn.execute(
                    query,
                    (
                        group["name"],
                        update.get("question"),
                        update.get("yes_label"),
                        update.get("no_label"),
                        now_text,
                        now_text,
                    ),
                )
                group_topic_ids[group_index] = cursor.lastrowid
                changed = True

        existing_columns = _existing_columns(conn)
        assigned: dict[int, int] = {}
        for group_index, group in enumerate(groups):
            topic_id = group_topic_ids[group_index]
            for index in group["indices"]:
                assigned[sent_articles[index - 1].id] = topic_id
        news_articles = {
            sent_articles[index - 1].id for index in news
        }
        for article in sent_articles:
            old = existing_columns.get(article.id, {})
            old_topic = old.get("topic_id")
            old_stance = old.get("stance")
            manual = bool(old.get("manual"))
            old_news = old.get("is_news", 0)
            new_topic = assigned.get(article.id)
            if old_topic is not None:
                if old_topic in matched_ids:
                    # Lo corregido a mano no sale de su tema.
                    if manual:
                        new_topic = old_topic
                elif new_topic is None:
                    # El tema descansa: si vuelve, se reconoce por sus columnas.
                    new_topic = old_topic
            if new_topic != old_topic:
                manual = False
            if manual:
                new_stance = old_stance
            elif article.id in stance_updates:
                new_stance = stance_updates[article.id]
            elif old_topic is not None and new_topic == old_topic:
                new_stance = old_stance
            else:
                new_stance = None
            new_news = 1 if article.id in news_articles and new_topic is None else 0
            if (
                old_topic != new_topic
                or old_stance != new_stance
                or bool(old_news) != bool(new_news)
            ):
                changed = True
            conn.execute(
                """
                INSERT INTO opinion_columns
                  (article_id, topic_id, stance, manual, is_news)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(article_id) DO UPDATE SET
                  topic_id = excluded.topic_id,
                  stance = excluded.stance,
                  manual = excluded.manual,
                  is_news = excluded.is_news
                """,
                (
                    article.id,
                    new_topic,
                    new_stance,
                    1 if manual else 0,
                    new_news,
                ),
            )

        cutoff = _iso(now - timedelta(days=_STALE_DAYS))
        cursor = conn.execute(
            "DELETE FROM opinion_topics WHERE active = 0 AND updated_at < ?",
            (cutoff,),
        )
        if cursor.rowcount:
            changed = True
        if changed:
            conn.execute(
                "UPDATE opinion_state SET updated_at = ? WHERE id = 1",
                (now_text,),
            )
    return changed


# --- página ---------------------------------------------------------------


def _round_order(columns: Sequence[dict]) -> list[dict]:
    """Por vueltas: una columna de cada medio y, dentro, la mejor colocada."""
    by_source: dict[str, list[dict]] = {}
    for column in columns:
        by_source.setdefault(column["article"].source_id, []).append(column)
    for group in by_source.values():
        group.sort(key=lambda item: _candidate_key((item["article"], item["position"])))
    ordered: list[dict] = []
    depth = 0
    while True:
        candidates: list[dict] = []
        for group in by_source.values():
            if depth < len(group):
                candidates.append(group[depth])
        if not candidates:
            break
        candidates.sort(
            key=lambda item: _candidate_key(
                (item["article"], item["position"])
            )
        )
        ordered.extend(candidates)
        depth += 1
    return ordered


def _column_payload(
    article,
    names: Mapping[str, str],
    generic: set[str],
) -> dict:
    source_name = names.get(article.source_id, article.source_id)
    return {
        "id": article.id,
        "title": article.title,
        "author": clean_author(article.author, source_name),
        "source_id": article.source_id,
        "source_name": source_name,
        "summary": summaries.display_summary(article.summary),
        "image": serialize.served_image(article.image, generic),
        "url": article.url,
        "first_seen": _iso(article.first_seen),
    }


def _page_candidates(
    conn,
    settings: Settings,
    now: datetime,
    excluded: frozenset[str],
) -> list[tuple]:
    since = now - timedelta(hours=settings.opinion_window_hours)
    raw = [
        (article, position)
        for article, position in storage.opinion_candidates(conn, since)
        if models.is_opinion(article) and article.source_id not in excluded
    ]
    raw.sort(key=_candidate_key)
    seen: set[tuple[str, str]] = set()
    result: list[tuple] = []
    for article, position in raw:
        key = (article.source_id, _title_key(article))
        if key in seen:
            continue
        seen.add(key)
        result.append((article, position))
    return result


def build_page(
    conn,
    settings: Settings,
    now: datetime,
    excluded: frozenset[str],
    generic: set[str],
    names: Mapping[str, str],
    ranked: Sequence[models.OpinionItem],
) -> dict:
    """Página de opinión (temas, viñetas y sueltos), sin IA.

    `ranked` es la lista completa de `opinion.build_opinion`: calcularla cuesta
    segundos y quien llama ya la tiene.
    """
    candidates = _page_candidates(conn, settings, now, excluded)
    by_id = {article.id: (article, position) for article, position in candidates}
    column_rows = _existing_columns(conn)
    topics = [
        row
        for row in _existing_topics(conn)
        if row["active"]
    ]

    topic_payloads: list[tuple[int, int, int, dict]] = []
    shown: set[int] = set()
    for topic in topics:
        columns: list[dict] = []
        for article_id, row in column_rows.items():
            if row["topic_id"] != topic["id"] or row["is_news"]:
                continue
            pair = by_id.get(article_id)
            if pair is None:
                continue
            columns.append(
                {
                    "article": pair[0],
                    "position": pair[1],
                    "stance": row["stance"],
                }
            )
        if len(columns) < 3:
            continue
        n_sources = len({item["article"].source_id for item in columns})
        if n_sources < 2:
            continue
        debate = not topic["hidden"] and _qualifies(
            topic["question"],
            [(item["article"], item["stance"]) for item in columns],
            settings,
        )
        if debate:
            ordered: list[dict] = []
            for stance in _STANCE_VALUES:
                subset = [
                    item
                    for item in columns
                    if (item["stance"] if item["stance"] in _STANCE_VALUES else "unclear")
                    == stance
                ]
                ordered.extend(_round_order(subset))
            output_columns = [
                {
                    **_column_payload(item["article"], names, generic),
                    "stance": item["stance"]
                    if item["stance"] in _STANCE_VALUES
                    else "unclear",
                }
                for item in ordered
            ]
            question = topic["question"]
        else:
            ordered = _round_order(columns)
            output_columns = [
                {
                    **_column_payload(item["article"], names, generic),
                    "stance": None,
                }
                for item in ordered
            ]
            question = None
        shown.update(item["article"].id for item in columns)
        payload = {
            "id": topic["id"],
            "name": topic["name"],
            "question": question,
            "debate": debate,
            "yes_label": topic["yes_label"],
            "no_label": topic["no_label"],
            "n_columns": len(columns),
            "n_sources": n_sources,
            "columns": output_columns,
        }
        topic_payloads.append((-n_sources, -len(columns), topic["id"], payload))
    topic_payloads.sort(key=lambda item: item[:3])
    topic_list = [item[3] for item in topic_payloads]

    shown.update(
        article.id
        for article, _position in candidates
        if opinion_kinds.is_editorial(
            article, names.get(article.source_id, article.source_id)
        )
    )

    cartoon_list: list[dict] = []
    drawer_counts: dict[str, int] = {}
    cartoon_candidates = sorted(
        candidates,
        key=lambda pair: (pair[0].first_seen, pair[0].id),
        reverse=True,
    )
    for article, _position in cartoon_candidates:
        if not opinion_kinds.is_cartoon(
            article, settings.debates.cartoonists
        ):
            continue
        image = serialize.served_image(article.image, generic)
        if image is None:
            continue
        drawer = (
            opinion_kinds.normalize(
                _TRAILING_DOT.sub("", str(article.author or "").strip())
            )
            or article.source_id
        )
        if drawer_counts.get(drawer, 0) >= 2:
            continue
        drawer_counts[drawer] = drawer_counts.get(drawer, 0) + 1
        cartoon_list.append(
            {
                **_column_payload(article, names, generic),
                "full_image": opinion_kinds.full_cartoon_image(image),
            }
        )
        if len(cartoon_list) >= 12:
            break
    shown.update(item["id"] for item in cartoon_list)

    loose: list[dict] = []
    loose_counts: dict[str, int] = {}
    for item in ranked:
        article = item.article
        if article.id in shown:
            continue
        if column_rows.get(article.id, {}).get("is_news"):
            continue
        if loose_counts.get(article.source_id, 0) >= 2:
            continue
        loose_counts[article.source_id] = (
            loose_counts.get(article.source_id, 0) + 1
        )
        loose.append(_column_payload(article, names, generic))
        if len(loose) >= 24:
            break

    state = _state_row(conn)
    return {
        "updated_at": state["updated_at"] if state is not None else None,
        "n_columns": len(candidates),
        "n_sources": len({article.source_id for article, _ in candidates}),
        "topics": topic_list,
        "cartoons": cartoon_list,
        "loose": loose,
    }


# --- administración -------------------------------------------------------


def admin_topics(conn, settings: Settings, now: datetime) -> dict:
    """Temas activos con pregunta y sus columnas de la ventana."""
    since = now - timedelta(hours=settings.opinion_window_hours)
    topics = conn.execute(
        """
        SELECT id, name, question, yes_label, no_label, hidden
        FROM opinion_topics
        WHERE active = 1 AND question IS NOT NULL
        ORDER BY id
        """
    ).fetchall()
    rows = conn.execute(
        """
        SELECT ar.*, oc.topic_id AS opinion_topic_id,
               oc.stance AS opinion_stance, oc.manual AS opinion_manual,
               s.name AS source_name
        FROM opinion_columns oc
        JOIN articles ar ON ar.id = oc.article_id
        JOIN sources s ON s.id = ar.source_id
        WHERE oc.topic_id IS NOT NULL AND ar.first_seen >= ?
        ORDER BY ar.first_seen DESC, ar.id DESC
        """,
        (_iso(since),),
    ).fetchall()
    by_topic: dict[int, list[tuple[object, Mapping]]] = {}
    for row in rows:
        by_topic.setdefault(row["opinion_topic_id"], []).append(
            (storage._article(row), row)
        )
    items: list[dict] = []
    for topic in topics:
        columns_info = by_topic.get(topic["id"], [])
        debate = _qualifies(
            topic["question"],
            [
                (article, row["opinion_stance"])
                for article, row in columns_info
            ],
            settings,
        )
        columns = [
            {
                "id": article.id,
                "title": article.title,
                "author": clean_author(
                    article.author, row["source_name"]
                ),
                "source_name": row["source_name"],
                "url": article.url,
                "stance": row["opinion_stance"],
                "manual": bool(row["opinion_manual"]),
            }
            for article, row in columns_info
        ]
        items.append(
            {
                "id": topic["id"],
                "name": topic["name"],
                "question": topic["question"],
                "yes_label": topic["yes_label"],
                "no_label": topic["no_label"],
                "hidden": bool(topic["hidden"]),
                "debate": debate,
                "columns": columns,
            }
        )
    return {"items": items}


def set_hidden(conn, topic_id: int, hidden: bool) -> None:
    """Muestra u oculta la barra del tema."""
    row = conn.execute(
        "SELECT id FROM opinion_topics WHERE id = ?", (topic_id,)
    ).fetchone()
    if row is None:
        raise DebatesError(
            f"El tema {topic_id} no existe", not_found=True
        )
    with conn:
        conn.execute(
            "UPDATE opinion_topics SET hidden = ? WHERE id = ?",
            (1 if hidden else 0, topic_id),
        )


def set_stance(
    conn, topic_id: int, article_id: int, stance: str, question: str
) -> None:
    """Corrige a mano la postura de una columna; manda sobre la IA.

    `question` es la pregunta que veía el administrador: si ya es otra, se
    rechaza, porque su respuesta no valdría para la nueva.
    """
    if stance not in _STANCE_VALUES:
        raise DebatesError(
            "La postura tiene que ser yes, no o unclear"
        )
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        topic = conn.execute(
            "SELECT question FROM opinion_topics WHERE id = ?", (topic_id,)
        ).fetchone()
        if topic is None:
            raise DebatesError(f"El tema {topic_id} no existe", not_found=True)
        if topic["question"] != question:
            raise DebatesError(
                "La pregunta del tema ha cambiado: recarga la página y "
                "vuelve a elegir la postura"
            )
        cursor = conn.execute(
            "UPDATE opinion_columns SET stance = ?, manual = 1 "
            "WHERE article_id = ? AND topic_id = ?",
            (stance, article_id, topic_id),
        )
        if cursor.rowcount == 0:
            raise DebatesError(
                f"La columna {article_id} no está en el tema {topic_id}",
                not_found=True,
            )
