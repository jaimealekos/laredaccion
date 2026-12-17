"""Datos del usuario sobre las tablas creadas por `storage.connect`.

Eventos de lectura, perfil de interés, ajustes de la web, vistas temáticas,
resúmenes diarios y consumo de IA.
"""

import json
import sqlite3
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone

import numpy as np

from . import models

_MAX_EVENT_MS = 3_600_000
_ARTICLE_COLUMNS = (
    "id, source_id, url, title, summary, section, image, published_at, "
    "first_seen, last_seen, topic, subtopic, entities, kind, scope, "
    "embedding, story_id, author"
)


def add_events(
    conn: sqlite3.Connection,
    user_id: int | None,
    events: Sequence[models.NewEvent],
) -> int:
    """Inserta los eventos válidos y devuelve cuántos se guardaron."""
    inserted = 0
    with conn:
        for event in events:
            if event.type not in models.EVENT_TYPES or event.ms < 0:
                continue
            exists = conn.execute(
                "SELECT 1 FROM articles WHERE id = ?", (event.article_id,)
            ).fetchone()
            if exists is None:
                continue
            conn.execute(
                """
                INSERT INTO events (user_id, article_id, type, ms, ts)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    event.article_id,
                    event.type,
                    min(event.ms, _MAX_EVENT_MS),
                    _iso(event.ts),
                ),
            )
            inserted += 1
    return inserted


def events_since(
    conn: sqlite3.Connection, user_id: int | None, since: datetime
) -> list[models.Event]:
    """Eventos de una cuenta desde una fecha, ordenados por su marca de tiempo.

    `user_id=None` devuelve los de todas, como `list_views(None)`.
    """
    if user_id is None:
        rows = conn.execute(
            "SELECT id, article_id, type, ms, ts FROM events "
            "WHERE ts >= ? ORDER BY ts, id",
            (_iso(since),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, article_id, type, ms, ts FROM events "
            "WHERE user_id = ? AND ts >= ? ORDER BY ts, id",
            (user_id, _iso(since)),
        ).fetchall()
    return [
        models.Event(
            id=row["id"],
            article_id=row["article_id"],
            type=row["type"],
            ms=row["ms"],
            ts=_parse_dt(row["ts"]),
        )
        for row in rows
    ]


def load_profile(
    conn: sqlite3.Connection, user_id: int | None
) -> models.InterestProfile | None:
    """Perfil de interés de una cuenta, o `None` si todavía no existe."""
    if user_id is None:
        return None
    row = conn.execute(
        "SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)
    ).fetchone()
    if row is None:
        return None
    return models.InterestProfile(
        weights=json.loads(row["weights"]),
        vector=(
            models.blob_to_vec(row["vector"])
            if row["vector"] is not None
            else None
        ),
        text_hash=row["text_hash"],
        text_vector=(
            models.blob_to_vec(row["text_vector"])
            if row["text_vector"] is not None
            else None
        ),
        updated_at=_parse_dt(row["updated_at"]),
    )


def save_profile(
    conn: sqlite3.Connection,
    user_id: int,
    profile: models.InterestProfile,
) -> None:
    """Guarda el perfil de una cuenta."""
    with conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO user_profiles
              (user_id, weights, vector, text_hash, text_vector, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                json.dumps(profile.weights, ensure_ascii=False),
                (
                    models.vec_to_blob(profile.vector)
                    if profile.vector is not None
                    else None
                ),
                profile.text_hash,
                (
                    models.vec_to_blob(profile.text_vector)
                    if profile.text_vector is not None
                    else None
                ),
                _iso(profile.updated_at),
            ),
        )


def get_overrides(conn: sqlite3.Connection) -> dict:
    """Ajustes de la web con sus valores JSON ya decodificados."""
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {row["key"]: json.loads(row["value"]) for row in rows}


def set_overrides(conn: sqlite3.Connection, overrides: dict) -> None:
    """Guarda cada clave sin borrar las que no vienen; fusiona `weights`."""
    with conn:
        for key, value in overrides.items():
            if key == "weights":
                stored = conn.execute(
                    "SELECT value FROM settings WHERE key = 'weights'"
                ).fetchone()
                merged = json.loads(stored["value"]) if stored else {}
                merged.update(value)
                value = merged
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, json.dumps(value, ensure_ascii=False)),
            )


def get_user_overrides(
    conn: sqlite3.Connection, user_id: int
) -> dict:
    """Ajustes propios de una cuenta con sus valores JSON ya decodificados."""
    rows = conn.execute(
        "SELECT key, value FROM user_settings WHERE user_id = ?", (user_id,)
    ).fetchall()
    return {row["key"]: json.loads(row["value"]) for row in rows}


def set_user_overrides(
    conn: sqlite3.Connection, user_id: int, overrides: dict
) -> None:
    """Guarda ajustes de una cuenta; fusiona `weights` como los globales."""
    with conn:
        for key, value in overrides.items():
            if key == "weights":
                stored = conn.execute(
                    "SELECT value FROM user_settings "
                    "WHERE user_id = ? AND key = 'weights'",
                    (user_id,),
                ).fetchone()
                merged = json.loads(stored["value"]) if stored else {}
                merged.update(value)
                value = merged
            conn.execute(
                """
                INSERT INTO user_settings (user_id, key, value)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value
                """,
                (user_id, key, json.dumps(value, ensure_ascii=False)),
            )


def create_view(
    conn: sqlite3.Connection,
    user_id: int | None,
    name: str,
    description: str,
    embedding: np.ndarray,
) -> models.View:
    """Crea una vista de una cuenta con un nombre único para ella."""
    if not name.strip():
        raise ValueError("La vista necesita un nombre")
    repeated = conn.execute(
        "SELECT 1 FROM views WHERE user_id IS ? AND lower(name) = lower(?)",
        (user_id, name),
    ).fetchone()
    if repeated is not None:
        raise ValueError(f"Ya existe una vista llamada '{name}'")

    created_at = _now()
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO views (user_id, name, description, embedding, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                name,
                description,
                models.vec_to_blob(embedding),
                _iso(created_at),
            ),
        )
    return models.View(
        id=cursor.lastrowid,
        name=name,
        description=description,
        embedding=models.blob_to_vec(models.vec_to_blob(embedding)),
        created_at=created_at,
    )


def list_views(
    conn: sqlite3.Connection, user_id: int | None
) -> list[models.View]:
    """Vistas de una cuenta, de la más antigua a la más reciente.

    `user_id=None` devuelve todas, que es lo que usa el ciclo al emparejar.
    """
    if user_id is None:
        rows = conn.execute(
            "SELECT * FROM views ORDER BY created_at, id"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM views WHERE user_id = ? ORDER BY created_at, id",
            (user_id,),
        ).fetchall()
    return [
        models.View(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            embedding=models.blob_to_vec(row["embedding"]),
            created_at=_parse_dt(row["created_at"]),
        )
        for row in rows
    ]


def delete_view(conn: sqlite3.Connection, view_id: int, user_id: int) -> None:
    """Borra la vista y sus coincidencias; falla si no existe o no es suya."""
    exists = conn.execute(
        "SELECT 1 FROM views WHERE id = ? AND user_id = ?",
        (view_id, user_id),
    ).fetchone()
    if exists is None:
        raise KeyError(f"Vista {view_id} no existe")
    with conn:
        conn.execute(
            "DELETE FROM view_matches WHERE view_id = ?", (view_id,)
        )
        conn.execute("DELETE FROM views WHERE id = ?", (view_id,))


def undecided_articles(
    conn: sqlite3.Connection, view_id: int, since: datetime
) -> list[models.Article]:
    """Artículos etiquetados que aún no se han evaluado para la vista."""
    rows = conn.execute(
        f"""
        SELECT {_ARTICLE_COLUMNS} FROM articles a
        WHERE a.tagged = 1 AND a.embedding IS NOT NULL AND a.first_seen >= ?
          AND NOT EXISTS (
            SELECT 1 FROM view_matches m
            WHERE m.view_id = ? AND m.article_id = a.id
          )
        ORDER BY a.first_seen ASC, a.id ASC
        """,
        (_iso(since), view_id),
    ).fetchall()
    return [_article(row) for row in rows]


def save_view_matches(
    conn: sqlite3.Connection, view_id: int, matches: Sequence[tuple[int, bool]]
) -> None:
    """Guarda (o sustituye) el resultado de la vista para cada artículo."""
    with conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO view_matches (view_id, article_id, match)
            VALUES (?, ?, ?)
            """,
            [(view_id, article_id, 1 if match else 0) for article_id, match in matches],
        )


def view_story_ids(conn: sqlite3.Connection, view_id: int) -> set[int]:
    """Ids de historia de los artículos que coinciden con la vista."""
    rows = conn.execute(
        """
        SELECT DISTINCT a.story_id FROM view_matches m
        JOIN articles a ON a.id = m.article_id
        WHERE m.view_id = ? AND m.match = 1 AND a.story_id IS NOT NULL
        """,
        (view_id,),
    ).fetchall()
    return {row["story_id"] for row in rows}


def save_digest(
    conn: sqlite3.Connection,
    day: date,
    text: str,
    detail: list | None = None,
) -> models.Digest:
    """Guarda el resumen del día, sustituyendo el que hubiera."""
    created_at = _now()
    with conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO digests (day, text, detail, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                day.isoformat(),
                text,
                json.dumps(detail, ensure_ascii=False)
                if detail is not None
                else None,
                _iso(created_at),
            ),
        )
    row = conn.execute(
        "SELECT * FROM digests WHERE day = ?", (day.isoformat(),)
    ).fetchone()
    return _digest_row(row)


def latest_digest(conn: sqlite3.Connection) -> models.Digest | None:
    """Resumen del día más reciente, o `None` si no hay ninguno."""
    row = conn.execute(
        "SELECT * FROM digests ORDER BY day DESC, id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    return _digest_row(row)


def list_digest_days(conn: sqlite3.Connection) -> list[models.Digest]:
    """Resúmenes guardados, del día más reciente al más antiguo."""
    rows = conn.execute(
        "SELECT * FROM digests ORDER BY day DESC, id DESC"
    ).fetchall()
    return [_digest_row(row) for row in rows]


def digest_for_day(
    conn: sqlite3.Connection, day: date
) -> models.Digest | None:
    """Resumen de un día concreto, o `None` si no existe."""
    row = conn.execute(
        "SELECT * FROM digests WHERE day = ?", (day.isoformat(),)
    ).fetchone()
    if row is None:
        return None
    return _digest_row(row)


def _digest_row(row: sqlite3.Row) -> models.Digest:
    return models.Digest(
        id=row["id"],
        day=date.fromisoformat(row["day"]),
        text=row["text"],
        created_at=_parse_dt(row["created_at"]),
        detail=(
            json.loads(row["detail"])
            if row["detail"] is not None
            else None
        ),
    )


def record_ai_usage(
    conn: sqlite3.Connection, rec: models.UsageRecord
) -> None:
    """Registra un consumo, sin duplicar si el `request_id` ya estaba."""
    with conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO ai_usage
              (ts, kind, model, provider, prompt_tokens, completion_tokens,
               allowance_usd, request_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _iso(rec.ts),
                rec.kind,
                rec.model,
                rec.provider,
                rec.prompt_tokens,
                rec.completion_tokens,
                rec.allowance_usd,
                rec.request_id,
            ),
        )


def ai_usage_summary(
    conn: sqlite3.Connection, now: datetime
) -> models.UsageSummary:
    """Consumo de hoy y del mes en curso (UTC), separado por tipo."""
    now = now.astimezone(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    month_start = day_start.replace(day=1)
    if month_start.month == 12:
        month_end = month_start.replace(year=month_start.year + 1, month=1)
    else:
        month_end = month_start.replace(month=month_start.month + 1)

    today = _usage_by_kind(conn, day_start, day_end)
    month = _usage_by_kind(conn, month_start, month_end)
    calls_row = conn.execute(
        "SELECT COUNT(*) AS n FROM ai_usage WHERE ts >= ? AND ts < ?",
        (_iso(day_start), _iso(day_end)),
    ).fetchone()
    return models.UsageSummary(
        today=today, month=month, calls_today=calls_row["n"]
    )


def _usage_by_kind(
    conn: sqlite3.Connection, start: datetime, end: datetime
) -> dict[str, float]:
    rows = conn.execute(
        """
        SELECT kind, SUM(allowance_usd) AS total FROM ai_usage
        WHERE ts >= ? AND ts < ?
        GROUP BY kind
        """,
        (_iso(start), _iso(end)),
    ).fetchall()
    return {row["kind"]: row["total"] for row in rows}


def ai_usage_month_spent(
    conn: sqlite3.Connection, provider: str, now: datetime
) -> float:
    """Gasto del mes en curso (Madrid) de un proveedor, en USD."""
    today = now.astimezone(timezone.utc).astimezone(models.TZ).date()
    start, end = _month_bounds(today.replace(day=1))
    row = conn.execute(
        """
        SELECT COALESCE(SUM(allowance_usd), 0.0) AS usd FROM ai_usage
        WHERE provider = ? AND ts >= ? AND ts < ?
        """,
        (provider, _iso(start), _iso(end)),
    ).fetchone()
    return float(row["usd"])


def ai_usage_month_spent_total(
    conn: sqlite3.Connection, now: datetime
) -> float:
    """Gasto del mes en curso (Madrid) de todos los proveedores, en USD."""
    today = now.astimezone(timezone.utc).astimezone(models.TZ).date()
    start, end = _month_bounds(today.replace(day=1))
    row = conn.execute(
        """
        SELECT COALESCE(SUM(allowance_usd), 0.0) AS usd FROM ai_usage
        WHERE ts >= ? AND ts < ?
        """,
        (_iso(start), _iso(end)),
    ).fetchone()
    return float(row["usd"])


def ai_usage_report(
    conn: sqlite3.Connection, now: datetime
) -> models.UsageReport:
    """Consumo de IA por días y meses de Madrid, con previsión del mes."""
    now_utc = now.astimezone(timezone.utc)
    today = now_utc.astimezone(models.TZ).date()
    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    month_start = today.replace(day=1)
    month_end = _next_month(month_start)
    month_days = [
        month_start + timedelta(days=offset)
        for offset in range((month_end - month_start).days)
    ]
    month_start_utc, month_end_utc = _month_bounds(month_start)

    week = tuple(_day_bucket(conn, day) for day in days)
    month = tuple(_day_bucket(conn, day) for day in month_days)
    year = tuple(
        _month_bucket(conn, year_value, month_value)
        for year_value, month_value in _last_months(month_start, 12)
    )
    by_kind = _group_buckets(
        conn, "kind", month_start_utc, month_end_utc
    )
    by_model = _group_buckets(
        conn, "model", month_start_utc, month_end_utc
    )
    by_provider = _group_buckets(
        conn, "provider", month_start_utc, month_end_utc
    )
    spent = sum(bucket.usd for bucket in month)
    projection = _usage_projection(
        conn, now_utc, month_start, month_start_utc, month_end_utc, spent
    )
    day_start = _local_midnight(today)
    day_end = _local_midnight(today + timedelta(days=1))
    by_kind_today = _group_buckets(conn, "kind", day_start, day_end)
    month_kinds_by_day = _month_kinds_by_day(
        conn, month_days, month_start_utc, month_end_utc
    )

    return models.UsageReport(
        generated_at=now_utc,
        week=week,
        month=month,
        year=year,
        by_kind=by_kind,
        by_model=by_model,
        by_provider=by_provider,
        projection=projection,
        month_kinds_by_day=month_kinds_by_day,
        by_kind_today=by_kind_today,
    )


def _day_bucket(
    conn: sqlite3.Connection, day: date
) -> models.UsageBucket:
    start = _local_midnight(day)
    end = _local_midnight(day + timedelta(days=1))
    return _range_bucket(conn, day.isoformat(), start, end)


def _month_bucket(
    conn: sqlite3.Connection, year: int, month: int
) -> models.UsageBucket:
    start_date = date(year, month, 1)
    key = f"{year:04d}-{month:02d}"
    return _range_bucket(
        conn, key, *_month_bounds(start_date)
    )


def _range_bucket(
    conn: sqlite3.Connection,
    key: str,
    start: datetime,
    end: datetime,
) -> models.UsageBucket:
    row = conn.execute(
        """
        SELECT COUNT(*) AS calls,
               COALESCE(SUM(allowance_usd), 0.0) AS usd,
               COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
               COALESCE(SUM(completion_tokens), 0) AS completion_tokens
        FROM ai_usage
        WHERE ts >= ? AND ts < ?
        """,
        (_iso(start), _iso(end)),
    ).fetchone()
    return _usage_bucket(key, row)


def _group_buckets(
    conn: sqlite3.Connection,
    column: str,
    start: datetime,
    end: datetime,
) -> tuple[models.UsageBucket, ...]:
    if column not in ("kind", "model", "provider"):
        raise ValueError(f"Columna de consumo no válida: {column}")
    rows = conn.execute(
        f"""
        SELECT {column} AS key, COUNT(*) AS calls,
               COALESCE(SUM(allowance_usd), 0.0) AS usd,
               COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
               COALESCE(SUM(completion_tokens), 0) AS completion_tokens
        FROM ai_usage
        WHERE ts >= ? AND ts < ?
        GROUP BY {column}
        ORDER BY SUM(allowance_usd) DESC, {column}
        """,
        (_iso(start), _iso(end)),
    ).fetchall()
    return tuple(_usage_bucket(row["key"], row) for row in rows)


def _month_kinds_by_day(
    conn: sqlite3.Connection,
    days: Sequence[date],
    start: datetime,
    end: datetime,
) -> tuple[models.UsageKindDay, ...]:
    """Consumo de cada día del mes, desglosado por tipo de llamada."""
    rows = conn.execute(
        """
        SELECT ts, kind, prompt_tokens, completion_tokens, allowance_usd
        FROM ai_usage
        WHERE ts >= ? AND ts < ?
        """,
        (_iso(start), _iso(end)),
    ).fetchall()

    totals: dict[date, dict[str, dict[str, float | int]]] = {}
    for row in rows:
        day = _parse_dt(row["ts"]).astimezone(models.TZ).date()
        by_kind = totals.setdefault(day, {})
        entry = by_kind.setdefault(
            row["kind"],
            {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "usd": 0.0},
        )
        entry["calls"] += 1
        entry["prompt_tokens"] += row["prompt_tokens"]
        entry["completion_tokens"] += row["completion_tokens"]
        entry["usd"] += float(row["allowance_usd"])

    result: list[models.UsageKindDay] = []
    for day in days:
        by_kind = totals.get(day, {})
        ordered = sorted(
            by_kind.items(),
            key=lambda item: (-float(item[1]["usd"]), item[0]),
        )
        result.append(
            models.UsageKindDay(
                day=day.isoformat(),
                by_kind={
                    kind: models.UsageBucket(
                        key=kind,
                        usd=float(values["usd"]),
                        calls=int(values["calls"]),
                        prompt_tokens=int(values["prompt_tokens"]),
                        completion_tokens=int(values["completion_tokens"]),
                    )
                    for kind, values in ordered
                },
            )
        )
    return tuple(result)


def _usage_bucket(key: str, row: sqlite3.Row) -> models.UsageBucket:
    return models.UsageBucket(
        key=key,
        usd=float(row["usd"]),
        calls=row["calls"],
        prompt_tokens=row["prompt_tokens"],
        completion_tokens=row["completion_tokens"],
    )


def _usage_projection(
    conn: sqlite3.Connection,
    now: datetime,
    month_start: date,
    month_start_utc: datetime,
    month_end_utc: datetime,
    spent: float,
) -> models.UsageProjection:
    first = conn.execute("SELECT MIN(ts) AS ts FROM ai_usage").fetchone()
    first_ts = _parse_dt(first["ts"]) if first is not None else None
    since = month_start_utc if first_ts is None else max(month_start_utc, first_ts)
    elapsed = max(0.0, (now - since).total_seconds() / 86_400)
    remaining = max(
        0.0, (month_end_utc - now).total_seconds() / 86_400
    )
    if spent <= 0 or elapsed < 1 / 24:
        remaining_usd = 0.0
    else:
        remaining_usd = spent / elapsed * remaining

    return models.UsageProjection(
        month=f"{month_start.year:04d}-{month_start.month:02d}",
        spent_usd=spent,
        since=since,
        elapsed_days=elapsed,
        remaining_days=remaining,
        remaining_usd=remaining_usd,
        projected_total_usd=spent + remaining_usd,
    )


def _local_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=models.TZ)


def _month_bounds(first: date) -> tuple[datetime, datetime]:
    return (
        _local_midnight(first),
        _local_midnight(_next_month(first)),
    )


def _next_month(first: date) -> date:
    if first.month == 12:
        return date(first.year + 1, 1, 1)
    return date(first.year, first.month + 1, 1)


def _last_months(first: date, count: int) -> list[tuple[int, int]]:
    year, month = first.year, first.month
    months: list[tuple[int, int]] = []
    for _ in range(count):
        months.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    months.reverse()
    return months


def _article(row: sqlite3.Row) -> models.Article:
    return models.Article(
        id=row["id"],
        source_id=row["source_id"],
        url=row["url"],
        title=row["title"],
        summary=row["summary"],
        section=row["section"],
        image=row["image"],
        published_at=_parse_dt(row["published_at"]),
        first_seen=_parse_dt(row["first_seen"]),
        last_seen=_parse_dt(row["last_seen"]),
        topic=row["topic"],
        subtopic=row["subtopic"],
        entities=tuple(json.loads(row["entities"])),
        kind=row["kind"],
        scope=row["scope"],
        embedding=(
            models.blob_to_vec(row["embedding"])
            if row["embedding"] is not None
            else None
        ),
        story_id=row["story_id"],
        author=row["author"],
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    """Fecha ISO en UTC; una fecha sin zona se interpreta como UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None
