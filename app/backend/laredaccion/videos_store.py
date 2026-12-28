"""Acceso a SQL de la sección Vídeo: partidos, estado de trabajos y crónicas."""

import json
import sqlite3
from datetime import datetime, timezone

from .videos_sources import MatchData


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def get_job(
    conn: sqlite3.Connection, competition: str, job: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM video_state WHERE competition = ? AND job = ?",
        (competition, job),
    ).fetchone()


def job_payload(conn: sqlite3.Connection, competition: str, job: str) -> object:
    row = get_job(conn, competition, job)
    if row is None or row["payload_json"] is None:
        return None
    return json.loads(row["payload_json"])


def mark_job_ok(
    conn: sqlite3.Connection,
    competition: str,
    job: str,
    now: datetime,
    payload: object | None = None,
) -> None:
    payload_text = None if payload is None else _json(payload)
    with conn:
        conn.execute(
            """
            INSERT INTO video_state
              (competition, job, attempted_at, ok, payload_json)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(competition, job) DO UPDATE SET
              attempted_at = excluded.attempted_at,
              ok = 1,
              payload_json = excluded.payload_json
            """,
            (competition, job, _iso(now), payload_text),
        )


def mark_job_failed(
    conn: sqlite3.Connection,
    competition: str,
    job: str,
    now: datetime,
) -> None:
    with conn:
        conn.execute(
            """
            INSERT INTO video_state
              (competition, job, attempted_at, ok, payload_json)
            VALUES (?, ?, ?, 0, NULL)
            ON CONFLICT(competition, job) DO UPDATE SET
              attempted_at = excluded.attempted_at,
              ok = 0
            """,
            (competition, job, _iso(now)),
        )


def latest_season(conn: sqlite3.Connection, competition: str) -> str | None:
    row = conn.execute(
        """
        SELECT season FROM video_matches
        WHERE competition = ?
        ORDER BY season DESC
        LIMIT 1
        """,
        (competition,),
    ).fetchone()
    return row["season"] if row is not None else None


def list_matches(
    conn: sqlite3.Connection,
    competition: str,
    season: str | None = None,
) -> list[sqlite3.Row]:
    if season is None:
        return conn.execute(
            """
            SELECT * FROM video_matches
            WHERE competition = ?
            ORDER BY (round IS NULL), round, kickoff, id
            """,
            (competition,),
        ).fetchall()
    return conn.execute(
        """
        SELECT * FROM video_matches
        WHERE competition = ? AND season = ?
        ORDER BY (round IS NULL), round, kickoff, id
        """,
        (competition, season),
    ).fetchall()


def matches_without_round(
    conn: sqlite3.Connection, competition: str, season: str
) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM video_matches
        WHERE competition = ? AND season = ? AND round IS NULL
        LIMIT 1
        """,
        (competition, season),
    ).fetchone()
    return row is not None


def has_kickoff_between(
    conn: sqlite3.Connection,
    competition: str,
    start: datetime,
    end: datetime,
) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM video_matches
        WHERE competition = ? AND kickoff >= ? AND kickoff <= ?
        LIMIT 1
        """,
        (competition, _iso(start), _iso(end)),
    ).fetchone()
    return row is not None


_MATCH_VISIBLE = (
    "season",
    "kickoff",
    "time_valid",
    "state",
    "status",
    "home_id",
    "home_name",
    "home_logo",
    "away_id",
    "away_name",
    "away_logo",
    "home_score",
    "away_score",
    "goals_json",
)


def upsert_matches(
    conn: sqlite3.Connection,
    competition: str,
    season: str,
    matches: object,
) -> bool:
    """Guarda el calendario sin pisar jornada, vídeos ni crónicas."""
    changed = False
    with conn:
        for match in matches:
            if not isinstance(match, MatchData):
                continue
            goals_text = _json(list(match.goals))
            values = {
                "season": season,
                "kickoff": match.kickoff,
                "time_valid": 1 if match.time_valid else 0,
                "state": match.state,
                "status": match.status,
                "home_id": match.home_id,
                "home_name": match.home_name,
                "home_logo": match.home_logo,
                "away_id": match.away_id,
                "away_name": match.away_name,
                "away_logo": match.away_logo,
                "home_score": match.home_score,
                "away_score": match.away_score,
                "goals_json": goals_text,
            }
            existing = conn.execute(
                """
                SELECT * FROM video_matches
                WHERE competition = ? AND id = ?
                """,
                (competition, match.id),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO video_matches
                      (competition, id, season, round, kickoff, time_valid,
                       state, status, home_id, home_name, home_logo,
                       away_id, away_name, away_logo, home_score,
                       away_score, goals_json)
                    VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                            ?, ?)
                    """,
                    (
                        competition,
                        match.id,
                        season,
                        match.kickoff,
                        1 if match.time_valid else 0,
                        match.state,
                        match.status,
                        match.home_id,
                        match.home_name,
                        match.home_logo,
                        match.away_id,
                        match.away_name,
                        match.away_logo,
                        match.home_score,
                        match.away_score,
                        goals_text,
                    ),
                )
                changed = True
                continue
            if any(existing[column] != values[column] for column in _MATCH_VISIBLE):
                changed = True
            score_changed = (
                match.state == "post"
                and existing["state"] == "post"
                and (
                    existing["home_score"] != match.home_score
                    or existing["away_score"] != match.away_score
                )
            )
            if score_changed:
                conn.execute(
                    """
                    UPDATE video_matches SET
                      season = ?, kickoff = ?, time_valid = ?, state = ?,
                      status = ?, home_id = ?, home_name = ?, home_logo = ?,
                      away_id = ?, away_name = ?, away_logo = ?,
                      home_score = ?, away_score = ?, goals_json = ?,
                      embed_id = NULL, link_id = NULL,
                      video_tries = 0, video_next = NULL
                    WHERE competition = ? AND id = ?
                    """,
                    (
                        season,
                        match.kickoff,
                        1 if match.time_valid else 0,
                        match.state,
                        match.status,
                        match.home_id,
                        match.home_name,
                        match.home_logo,
                        match.away_id,
                        match.away_name,
                        match.away_logo,
                        match.home_score,
                        match.away_score,
                        goals_text,
                        competition,
                        match.id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE video_matches SET
                      season = ?, kickoff = ?, time_valid = ?, state = ?,
                      status = ?, home_id = ?, home_name = ?, home_logo = ?,
                      away_id = ?, away_name = ?, away_logo = ?,
                      home_score = ?, away_score = ?, goals_json = ?
                    WHERE competition = ? AND id = ?
                    """,
                    (
                        season,
                        match.kickoff,
                        1 if match.time_valid else 0,
                        match.state,
                        match.status,
                        match.home_id,
                        match.home_name,
                        match.home_logo,
                        match.away_id,
                        match.away_name,
                        match.away_logo,
                        match.home_score,
                        match.away_score,
                        goals_text,
                        competition,
                        match.id,
                    ),
                )
    return changed


def update_rounds(
    conn: sqlite3.Connection,
    competition: str,
    season: str,
    rounds: dict[tuple[str, str], int],
) -> bool:
    changed = False
    with conn:
        for (home_id, away_id), round_no in rounds.items():
            cursor = conn.execute(
                """
                UPDATE video_matches SET round = ?
                WHERE competition = ? AND season = ?
                  AND home_id = ? AND away_id = ?
                  AND (round IS NULL OR round != ?)
                """,
                (
                    round_no,
                    competition,
                    season,
                    home_id,
                    away_id,
                    round_no,
                ),
            )
            if cursor.rowcount > 0:
                changed = True
    return changed


def update_rounds_by_id(
    conn: sqlite3.Connection,
    competition: str,
    season: str,
    rounds: dict[str, int],
) -> bool:
    """Pone la jornada a partidos con `round` nulo, por id de partido."""
    changed = False
    with conn:
        for match_id, round_no in rounds.items():
            cursor = conn.execute(
                """
                UPDATE video_matches SET round = ?
                WHERE competition = ? AND season = ? AND id = ?
                  AND round IS NULL
                """,
                (round_no, competition, season, match_id),
            )
            if cursor.rowcount > 0:
                changed = True
    return changed


def matches_for_videos(
    conn: sqlite3.Connection,
    competition: str,
    kickoff_max: datetime,
    now: datetime,
    limit: int,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM video_matches
        WHERE competition = ? AND state = 'post'
          AND home_score IS NOT NULL AND away_score IS NOT NULL
          AND embed_id IS NULL
          AND kickoff <= ?
          AND (video_next IS NULL OR video_next <= ?)
        ORDER BY kickoff DESC, id DESC
        LIMIT ?
        """,
        (competition, _iso(kickoff_max), _iso(now), limit),
    ).fetchall()


def set_embed_id(
    conn: sqlite3.Connection, competition: str, match_id: str, embed_id: str
) -> None:
    with conn:
        conn.execute(
            """
            UPDATE video_matches SET embed_id = ?
            WHERE competition = ? AND id = ?
            """,
            (embed_id, competition, match_id),
        )


def set_link_id(
    conn: sqlite3.Connection, competition: str, match_id: str, link_id: str
) -> None:
    with conn:
        conn.execute(
            """
            UPDATE video_matches SET link_id = ?
            WHERE competition = ? AND id = ?
            """,
            (link_id, competition, match_id),
        )


def schedule_video(
    conn: sqlite3.Connection,
    competition: str,
    match_id: str,
    tries: int,
    next_at: str,
) -> None:
    with conn:
        conn.execute(
            """
            UPDATE video_matches SET video_tries = ?, video_next = ?
            WHERE competition = ? AND id = ?
            """,
            (tries, next_at, competition, match_id),
        )


def set_video_next(
    conn: sqlite3.Connection,
    competition: str,
    match_id: str,
    next_at: str,
) -> None:
    with conn:
        conn.execute(
            """
            UPDATE video_matches SET video_next = ?
            WHERE competition = ? AND id = ?
            """,
            (next_at, competition, match_id),
        )


def matches_for_news(
    conn: sqlite3.Connection,
    competition: str,
    kickoff_min: datetime,
    kickoff_max: datetime,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM video_matches
        WHERE competition = ? AND state = 'post'
          AND kickoff >= ? AND kickoff <= ?
        ORDER BY kickoff, id
        """,
        (
            competition,
            _iso(kickoff_min),
            _iso(kickoff_max),
        ),
    ).fetchall()


def articles_in_window(
    conn: sqlite3.Connection,
    start: datetime,
    end: datetime,
) -> list[sqlite3.Row]:
    """Artículos de la ventana por el índice de first_seen, sin embedding."""
    return conn.execute(
        """
        SELECT ar.id, ar.source_id, s.name AS source_name, ar.title, ar.url
        FROM articles ar
        JOIN sources s ON s.id = ar.source_id
        WHERE ar.first_seen >= ? AND ar.first_seen <= ?
          AND s.enabled = 1 AND s.removed = 0
        ORDER BY ar.first_seen ASC, ar.id ASC
        """,
        (_iso(start), _iso(end)),
    ).fetchall()


def update_news(
    conn: sqlite3.Connection,
    competition: str,
    match_id: str,
    news: list[dict[str, str]],
    news_until: datetime,
) -> bool:
    existing = conn.execute(
        """
        SELECT news_json FROM video_matches
        WHERE competition = ? AND id = ?
        """,
        (competition, match_id),
    ).fetchone()
    news_text = _json(news)
    changed = existing is not None and existing["news_json"] != news_text
    with conn:
        conn.execute(
            """
            UPDATE video_matches
            SET news_json = ?, news_until = ?
            WHERE competition = ? AND id = ?
            """,
            (news_text, _iso(news_until), competition, match_id),
        )
    return changed
