"""Ranking de medios por actividad en un periodo.

Cuenta noticias publicadas y titulares cambiados por medio. Las
lecturas van en bloque, nunca una consulta por artículo o por historia.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from . import models

_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_BATCH_SIZE = 500


@dataclass(frozen=True)
class MediaStats:
    """Actividad de un medio en el periodo."""

    source_id: str
    source_name: str
    ideology: str | None
    published: int
    title_changes: int


@dataclass(frozen=True)
class Period:
    """Periodo natural en hora de Madrid; `end` es el día incluido."""

    start_date: date
    end_date: date
    start: datetime
    end: datetime
    label: str


def period_range(period: str, offset: int, now: datetime) -> Period:
    """Calcula el periodo natural (semana o mes) pedido, en Madrid."""
    if period not in ("week", "month"):
        raise ValueError("period debe ser week o month")
    if not 0 <= offset <= 12:
        raise ValueError("offset debe estar entre 0 y 12")

    local = now.astimezone(models.TZ)
    if period == "week":
        monday = local.date() - timedelta(days=local.weekday())
        start_date = monday - timedelta(weeks=offset)
        end_date = start_date + timedelta(days=6)
        label = _week_label(start_date, end_date)
    else:
        index = local.year * 12 + local.month - 1 - offset
        year, month_index = divmod(index, 12)
        month = month_index + 1
        start_date = date(year, month, 1)
        next_index = index + 1
        next_year, next_month_index = divmod(next_index, 12)
        next_month = next_month_index + 1
        end_date = date(next_year, next_month, 1) - timedelta(days=1)
        label = f"{_MONTHS[month - 1].capitalize()} de {year}"

    start = datetime.combine(start_date, time.min, tzinfo=models.TZ)
    end = datetime.combine(
        end_date + timedelta(days=1), time.min, tzinfo=models.TZ
    )
    return Period(
        start_date=start_date,
        end_date=end_date,
        start=start,
        end=end,
        label=label,
    )


def _week_label(start: date, end: date) -> str:
    if start.month == end.month:
        return (
            f"Semana del {start.day} al {end.day} de "
            f"{_MONTHS[start.month - 1]}"
        )
    return (
        f"Semana del {start.day} de {_MONTHS[start.month - 1]} "
        f"al {end.day} de {_MONTHS[end.month - 1]}"
    )


def media_ranking(
    conn,
    start: datetime,
    end: datetime,
) -> list[MediaStats]:
    """Estadísticas por medio no quitado con actividad en `[start, end)`."""
    source_rows = conn.execute(
        "SELECT id, name, ideology FROM sources WHERE removed = 0"
    ).fetchall()
    source_rows = sorted(
        source_rows,
        key=lambda row: (models.sort_key(row["name"]), row["id"]),
    )
    start_text = _iso(start)
    end_text = _iso(end)
    published = _counts_by_source(
        conn,
        "SELECT source_id, COUNT(*) AS n FROM articles "
        "WHERE first_seen >= ? AND first_seen < ? GROUP BY source_id",
        (start_text, end_text),
    )
    changed = _counts_by_source(
        conn,
        """
        SELECT a.source_id AS source_id, COUNT(*) AS n
        FROM article_titles t
        JOIN articles a ON a.id = t.article_id
        WHERE t.seen_at >= ? AND t.seen_at < ?
          -- Solo cambios de la vía inicial del artículo (como `title_changed`
          -- en la API): la primera versión de esa vía no es un cambio.
          AND t.origin = (
            SELECT t3.origin FROM article_titles t3
            WHERE t3.article_id = t.article_id
            ORDER BY t3.seen_at, t3.id LIMIT 1
          )
          AND t.id NOT IN (
            SELECT MIN(t2.id) FROM article_titles t2
            GROUP BY t2.article_id, t2.origin
          )
        GROUP BY a.source_id
        """,
        (start_text, end_text),
    )
    return [
        MediaStats(
            source_id=row["id"],
            source_name=row["name"],
            ideology=row["ideology"],
            published=published.get(row["id"], 0),
            title_changes=changed.get(row["id"], 0),
        )
        for row in source_rows
    ]


def _counts_by_source(conn, query: str, params: Sequence) -> dict[str, int]:
    rows = conn.execute(query, params).fetchall()
    return {row["source_id"]: row["n"] for row in rows}


def _chunks(values: Sequence, size: int = _BATCH_SIZE) -> list[list]:
    return [
        list(values[index : index + size])
        for index in range(0, len(values), size)
    ]


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)
