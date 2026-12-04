"""Esquema SQLite y acceso a los datos de noticias.

Las fechas se guardan como texto ISO 8601 UTC; los vectores, como float32
little-endian; `entities` y `rss_urls`, como listas JSON.
"""

import json
import logging
import sqlite3
import zlib
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from . import models, secretbox

_LOGGER = logging.getLogger(__name__)

SecretBoxError = secretbox.SecretBoxError

_SCHEMA_VERSION = 1
_PENDING_MAX_ATTEMPTS = 3
_USAGE_RETENTION_DAYS = 400
_BUSY_TIMEOUT_MS = 5000
GENERIC_IMAGE_WINDOW_DAYS = 7

# Tabla añadida el 01/12/2026: va aparte para crearla también en bases existentes.
_FRONT_SNAPSHOTS_DDL = """
CREATE TABLE IF NOT EXISTS front_snapshots (
  id INTEGER PRIMARY KEY,
  slot TEXT NOT NULL UNIQUE,
  taken_at TEXT NOT NULL,
  data BLOB NOT NULL
);
"""

# Tabla añadida el 02/12/2026: pares de historias descartados por DeepSeek.
_STORY_MERGE_REJECTIONS_DDL = """
CREATE TABLE IF NOT EXISTS story_merge_rejections (
  story_a INTEGER NOT NULL,
  story_b INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (story_a, story_b)
);
"""

# Tablas añadidas el 03/12/2026: cuentas, sesiones y datos por usuario. Van
# aparte para crearlas también en bases existentes.
_USERS_DDL = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT,
  is_admin INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  invite_hash TEXT,
  invite_expires TEXT
);
"""

_SESSIONS_DDL = """
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
"""

_USER_SETTINGS_DDL = """
CREATE TABLE IF NOT EXISTS user_settings (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY (user_id, key)
);
"""

_USER_PROFILES_DDL = """
CREATE TABLE IF NOT EXISTS user_profiles (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  weights TEXT NOT NULL,
  vector BLOB,
  text_hash TEXT NOT NULL,
  text_vector BLOB,
  updated_at TEXT NOT NULL
);
"""

_USER_TABLES_DDL = (
    _USERS_DDL + _SESSIONS_DDL + _USER_SETTINGS_DDL + _USER_PROFILES_DDL
)

# Tabla añadida el 03/12/2026: cuenta de Gmail configurada desde la web.
_MAIL_CONFIG_DDL = """
CREATE TABLE IF NOT EXISTS mail_config (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  address TEXT NOT NULL,
  app_password TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

# Tablas y columna añadidas el 03/12/2026: configuración del motor de IA.
_AI_CONFIG_DDL = """
CREATE TABLE IF NOT EXISTS ai_config (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  chat_provider TEXT NOT NULL,
  chat_model TEXT NOT NULL,
  embed_provider TEXT NOT NULL,
  monthly_budget_usd REAL,
  updated_at TEXT NOT NULL
);
"""

_AI_KEYS_DDL = """
CREATE TABLE IF NOT EXISTS ai_keys (
  provider TEXT PRIMARY KEY,
  api_key TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

_AI_TABLES_DDL = _AI_CONFIG_DDL + _AI_KEYS_DDL

_SCHEMA = _USER_TABLES_DDL + _MAIL_CONFIG_DDL + _AI_TABLES_DDL + """
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  home_url TEXT NOT NULL,
  rss_urls TEXT NOT NULL,
  scrape_home INTEGER NOT NULL,
  selector TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  cadence_min INTEGER,
  origin TEXT NOT NULL DEFAULT 'config',
  removed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS fetches (
  id INTEGER PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES sources(id),
  ts TEXT NOT NULL,
  ok INTEGER NOT NULL,
  error TEXT,
  n_items INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS fetches_source_ts ON fetches(source_id, ts);
CREATE TABLE IF NOT EXISTS stories (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  centroid BLOB NOT NULL,
  n_articles INTEGER NOT NULL,
  first_seen TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS stories_updated ON stories(updated_at);
CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES sources(id),
  url TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  summary TEXT,
  section TEXT,
  image TEXT,
  published_at TEXT,
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  topic TEXT,
  subtopic TEXT,
  entities TEXT NOT NULL DEFAULT '[]',
  kind TEXT,
  scope TEXT,
  embedding BLOB,
  tagged INTEGER NOT NULL DEFAULT 0,
  tag_attempts INTEGER NOT NULL DEFAULT 0,
  story_id INTEGER REFERENCES stories(id),
  author TEXT,
  author_checked INTEGER NOT NULL DEFAULT 0,
  image_checked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS articles_pending ON articles(tagged, tag_attempts);
CREATE INDEX IF NOT EXISTS articles_story ON articles(story_id);
CREATE INDEX IF NOT EXISTS articles_first_seen ON articles(first_seen);
CREATE TABLE IF NOT EXISTS appearances (
  fetch_id INTEGER NOT NULL REFERENCES fetches(id) ON DELETE CASCADE,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  position INTEGER,
  heading_level INTEGER,
  PRIMARY KEY (fetch_id, article_id)
);
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
  title, summary, content='articles', content_rowid='id',
  tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
  INSERT INTO articles_fts(rowid, title, summary)
  VALUES (new.id, new.title, new.summary);
END;
CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
  INSERT INTO articles_fts(articles_fts, rowid, title, summary)
  VALUES ('delete', old.id, old.title, old.summary);
END;
CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE OF title, summary ON articles BEGIN
  INSERT INTO articles_fts(articles_fts, rowid, title, summary)
  VALUES ('delete', old.id, old.title, old.summary);
  INSERT INTO articles_fts(rowid, title, summary)
  VALUES (new.id, new.title, new.summary);
END;
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  type TEXT NOT NULL,
  ms INTEGER NOT NULL,
  ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS profile (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  weights TEXT NOT NULL,
  vector BLOB,
  text_hash TEXT NOT NULL,
  text_vector BLOB,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS views (
  id INTEGER PRIMARY KEY,
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  description TEXT NOT NULL,
  embedding BLOB NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(user_id, name)
);
CREATE TABLE IF NOT EXISTS view_matches (
  view_id INTEGER NOT NULL REFERENCES views(id) ON DELETE CASCADE,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  match INTEGER NOT NULL,
  PRIMARY KEY (view_id, article_id)
);
CREATE TABLE IF NOT EXISTS digests (
  id INTEGER PRIMARY KEY,
  day TEXT NOT NULL UNIQUE,
  text TEXT NOT NULL,
  detail TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_usage (
  id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,
  model TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT 'opencode_go',
  prompt_tokens INTEGER NOT NULL,
  completion_tokens INTEGER NOT NULL,
  allowance_usd REAL NOT NULL,
  request_id TEXT NOT NULL UNIQUE
);
"""

_ARTICLE_COLUMNS = (
    "id, source_id, url, title, summary, section, image, published_at, "
    "first_seen, last_seen, topic, subtopic, entities, kind, scope, "
    "embedding, tag_attempts, story_id, author"
)
_STORY_COLUMNS = "id, title, centroid, n_articles, first_seen, updated_at"


def connect(db_path: Path) -> sqlite3.Connection:
    """Abre la base de datos y crea el esquema si aún no existe."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(_SCHEMA)
        conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        conn.commit()
    _migrate_articles(conn)
    _migrate_digests(conn)
    _migrate_sources(conn)
    conn.executescript(_USER_TABLES_DDL)
    _migrate_events_user_id(conn)
    _migrate_views_user_id(conn)
    _migrate_ai_usage_provider(conn)
    conn.executescript(_FRONT_SNAPSHOTS_DDL)
    conn.executescript(_STORY_MERGE_REJECTIONS_DDL)
    conn.executescript(_MAIL_CONFIG_DDL)
    conn.executescript(_AI_TABLES_DDL)
    encrypt_stored_secrets(conn)
    return conn


def secret_box(conn: sqlite3.Connection) -> secretbox.SecretBox:
    """Caja de secretos del directorio de datos de esta base."""
    row = conn.execute("PRAGMA database_list").fetchone()
    path = row["file"] if row is not None else ""
    data_dir = Path(path).parent if path else Path(".")
    return secretbox.SecretBox.for_data_dir(data_dir)


def encrypt_stored_secrets(conn: sqlite3.Connection) -> None:
    """Cifra los secretos que sigan en claro; es idempotente.

    Si la clave guardada no sirve, no se toca ningún secreto y se avisa: un
    secreto ilegible no debe impedir que arranque la aplicación.
    """
    try:
        box = secret_box(conn)
    except secretbox.SecretBoxError as exc:
        _LOGGER.warning(
            "No se pudieron cifrar los secretos guardados: %s", exc
        )
        return
    for table, id_column, value_column in (
        ("ai_keys", "provider", "api_key"),
        ("mail_config", "id", "app_password"),
    ):
        rows = conn.execute(
            f"SELECT {id_column} AS record_id, {value_column} AS value "
            f"FROM {table}"
        ).fetchall()
        for row in rows:
            value = row["value"]
            if not value or secretbox.is_encrypted(value):
                continue
            encrypted = box.encrypt(value, str(row["record_id"]))
            with conn:
                conn.execute(
                    f"UPDATE {table} SET {value_column} = ? "
                    f"WHERE {id_column} = ?",
                    (encrypted, row["record_id"]),
                )


def _migrate_events_user_id(conn: sqlite3.Connection) -> None:
    """Añade `user_id` a `events` en bases creadas antes del 03/12/2026."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(events)").fetchall()
    }
    if "user_id" not in columns:
        with conn:
            conn.execute(
                "ALTER TABLE events ADD COLUMN user_id INTEGER "
                "REFERENCES users(id) ON DELETE CASCADE"
            )


def _migrate_views_user_id(conn: sqlite3.Connection) -> None:
    """Reconstruye `views` con `user_id` y `UNIQUE(user_id, name)`.

    Conserva los ids para que `view_matches` siga apuntando a las mismas filas.
    """
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'views'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(views)").fetchall()
    }
    if "user_id" in columns:
        return

    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with conn:
            conn.execute(
                """
                CREATE TABLE views_new (
                  id INTEGER PRIMARY KEY,
                  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                  name TEXT NOT NULL,
                  description TEXT NOT NULL,
                  embedding BLOB NOT NULL,
                  created_at TEXT NOT NULL,
                  UNIQUE(user_id, name)
                )
                """
            )
            conn.execute(
                """
                INSERT INTO views_new
                  (id, user_id, name, description, embedding, created_at)
                SELECT id, NULL, name, description, embedding, created_at
                FROM views
                """
            )
            conn.execute("DROP TABLE views")
            conn.execute("ALTER TABLE views_new RENAME TO views")
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def _migrate_ai_usage_provider(conn: sqlite3.Connection) -> None:
    """Añade `provider` a `ai_usage`; las filas antiguas eran de OpenCode Go."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ai_usage'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(ai_usage)").fetchall()
    }
    if "provider" not in columns:
        with conn:
            conn.execute(
                "ALTER TABLE ai_usage ADD COLUMN provider TEXT NOT NULL "
                "DEFAULT 'opencode_go'"
            )


def _migrate_digests(conn: sqlite3.Connection) -> None:
    """Añade la columna de detalle a bases creadas antes."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'digests'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(digests)").fetchall()
    }
    if "detail" not in columns:
        with conn:
            conn.execute("ALTER TABLE digests ADD COLUMN detail TEXT")


def _migrate_sources(conn: sqlite3.Connection) -> None:
    """Añade `origin` y `removed` a `sources` en bases creadas antes."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sources'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(sources)").fetchall()
    }
    with conn:
        if "origin" not in columns:
            conn.execute(
                "ALTER TABLE sources ADD COLUMN origin TEXT NOT NULL "
                "DEFAULT 'config'"
            )
        if "removed" not in columns:
            conn.execute(
                "ALTER TABLE sources ADD COLUMN removed INTEGER NOT NULL "
                "DEFAULT 0"
            )


def _migrate_articles(conn: sqlite3.Connection) -> None:
    """Añade las columnas de firma e imagen a bases creadas antes."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'articles'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(articles)").fetchall()
    }
    with conn:
        if "author" not in columns:
            conn.execute("ALTER TABLE articles ADD COLUMN author TEXT")
        if "author_checked" not in columns:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN author_checked "
                "INTEGER NOT NULL DEFAULT 0"
            )
        if "image_checked" not in columns:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN image_checked "
                "INTEGER NOT NULL DEFAULT 0"
            )


def sync_sources(conn: sqlite3.Connection, sources: Sequence[models.SourceDef]) -> None:
    """Inserta fuentes nuevas y actualiza solo las del yaml no quitadas.

    Las fuentes quitadas desde el panel (`removed = 1`) y las añadidas desde
    él (`origin = 'panel'`) no se tocan ni se resucitan.
    """
    rows = [
        (
            source.id,
            source.name,
            source.category,
            source.home_url,
            json.dumps(list(source.rss_urls), ensure_ascii=False),
            1 if source.scrape_home else 0,
            source.selector,
        )
        for source in sources
    ]
    with conn:
        conn.executemany(
            """
            INSERT INTO sources
              (id, name, category, home_url, rss_urls, scrape_home, selector)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              name = excluded.name,
              category = excluded.category,
              home_url = excluded.home_url,
              rss_urls = excluded.rss_urls,
              scrape_home = excluded.scrape_home,
              selector = excluded.selector
            WHERE origin = 'config' AND removed = 0
            """,
            rows,
        )


def add_source(
    conn: sqlite3.Connection, source: models.SourceDef
) -> models.SourceRow:
    """Añade una fuente del panel o reactiva una que estaba quitada."""
    row = conn.execute(
        "SELECT removed FROM sources WHERE id = ?", (source.id,)
    ).fetchone()
    if row is not None and not row["removed"]:
        raise ValueError(f"La fuente '{source.id}' ya existe")

    values = (
        source.name,
        source.category,
        source.home_url,
        json.dumps(list(source.rss_urls), ensure_ascii=False),
        1 if source.scrape_home else 0,
        source.selector,
    )
    with conn:
        if row is None:
            conn.execute(
                """
                INSERT INTO sources
                  (id, name, category, home_url, rss_urls, scrape_home,
                   selector, enabled, origin, removed)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'panel', 0)
                """,
                (source.id, *values),
            )
        else:
            conn.execute(
                """
                UPDATE sources SET
                  name = ?, category = ?, home_url = ?, rss_urls = ?,
                  scrape_home = ?, selector = ?, enabled = 1,
                  origin = 'panel', removed = 0
                WHERE id = ?
                """,
                (*values, source.id),
            )

    return _source_row(
        conn.execute("SELECT * FROM sources WHERE id = ?", (source.id,)).fetchone()
    )


def remove_source(conn: sqlite3.Connection, source_id: str) -> None:
    """Marca una fuente como quitada sin borrar sus artículos ni historial."""
    row = conn.execute(
        "SELECT removed FROM sources WHERE id = ?", (source_id,)
    ).fetchone()
    if row is None or row["removed"]:
        raise KeyError(f"Fuente '{source_id}' no existe")
    with conn:
        conn.execute(
            "UPDATE sources SET removed = 1, enabled = 0 WHERE id = ?",
            (source_id,),
        )


def list_sources(
    conn: sqlite3.Connection, include_removed: bool = False
) -> list[models.SourceRow]:
    """Devuelve las fuentes ordenadas por nombre, sin las quitadas."""
    query = "SELECT * FROM sources"
    if not include_removed:
        query += " WHERE removed = 0"
    rows = conn.execute(query).fetchall()
    rows.sort(key=lambda row: (models.sort_key(row["name"]), row["id"]))
    return [_source_row(row) for row in rows]


def update_source(
    conn: sqlite3.Connection,
    source_id: str,
    enabled: bool | None,
    cadence_min: int | None,
    name: str | None = None,
    category: str | None = None,
) -> models.SourceRow:
    """Cambia solo los campos indicados y devuelve la fila actualizada."""
    row = conn.execute(
        "SELECT * FROM sources WHERE id = ? AND removed = 0", (source_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Fuente '{source_id}' no existe")

    assignments: list[str] = []
    params: list[object] = []
    if enabled is not None:
        assignments.append("enabled = ?")
        params.append(1 if enabled else 0)
    if cadence_min is not None:
        assignments.append("cadence_min = ?")
        params.append(None if cadence_min == 0 else cadence_min)
    if name is not None:
        assignments.append("name = ?")
        params.append(name)
    if category is not None:
        assignments.append("category = ?")
        params.append(category)

    if assignments:
        params.append(source_id)
        with conn:
            conn.execute(
                f"UPDATE sources SET {', '.join(assignments)} WHERE id = ?",
                params,
            )

    return _source_row(
        conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
    )


def last_attempts(conn: sqlite3.Connection) -> dict[str, datetime]:
    """Último intento de recogida (correcto o no) por fuente."""
    rows = conn.execute(
        "SELECT source_id, MAX(ts) AS ts FROM fetches GROUP BY source_id"
    ).fetchall()
    return {
        row["source_id"]: _parse_dt(row["ts"])
        for row in rows
        if row["ts"] is not None
    }


def record_fetch(
    conn: sqlite3.Connection,
    source_id: str,
    outcome: models.FetchOutcome,
    now: datetime,
) -> list[int]:
    """Guarda una recogida y sus artículos; devuelve los ids nuevos."""
    now_text = _iso(now)
    new_ids: list[int] = []

    with conn:
        cursor = conn.execute(
            """
            INSERT INTO fetches (source_id, ts, ok, error, n_items)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                source_id,
                now_text,
                1 if outcome.ok else 0,
                outcome.error,
                len(outcome.items),
            ),
        )
        fetch_id = cursor.lastrowid

        for item in outcome.items:
            existing = conn.execute(
                "SELECT id FROM articles WHERE url = ?", (item.url,)
            ).fetchone()
            if existing is None:
                cursor = conn.execute(
                    """
                    INSERT INTO articles
                      (source_id, url, title, summary, section, image,
                       published_at, first_seen, last_seen, author)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.source_id,
                        item.url,
                        item.title,
                        item.summary,
                        item.section,
                        item.image,
                        _iso(item.published_at) if item.published_at else None,
                        now_text,
                        now_text,
                        item.author,
                    ),
                )
                article_id = cursor.lastrowid
                new_ids.append(article_id)
            else:
                article_id = existing["id"]
                conn.execute(
                    """
                    UPDATE articles SET
                      last_seen = ?,
                      -- Titular guardado con antetítulo delante (antes de
                      -- separarlo en fetcher): se cambia por el limpio.
                      title = CASE
                        WHEN length(title) > length(?) AND substr(title, -length(?)) = ?
                        THEN ? ELSE title END,
                      summary = COALESCE(summary, ?),
                      image = COALESCE(image, ?),
                      published_at = COALESCE(published_at, ?),
                      author = COALESCE(author, ?)
                    WHERE id = ?
                    """,
                    (
                        now_text,
                        item.title,
                        item.title,
                        item.title,
                        item.title,
                        item.summary,
                        item.image,
                        _iso(item.published_at) if item.published_at else None,
                        item.author,
                        article_id,
                    ),
                )

            if item.position is not None:
                conn.execute(
                    """
                    INSERT INTO appearances
                      (fetch_id, article_id, position, heading_level)
                    VALUES (?, ?, ?, ?)
                    """,
                    (fetch_id, article_id, item.position, item.heading_level),
                )

    return new_ids


def source_front(
    conn: sqlite3.Connection,
    source_id: str,
    at: datetime | None = None,
) -> tuple[datetime | None, list[tuple[models.Article, int | None, int | None]]]:
    """Última portada correcta de un medio, en orden de portada.

    Con `at`, usa la última recogida correcta con `ts <= at`; sin él, la más
    reciente. Incluye todo lo visto en esa recogida (`last_seen` igual a su
    hora): los titulares solo del RSS no tienen aparición y van al final sin
    posición.
    """
    exists = conn.execute(
        "SELECT 1 FROM sources WHERE id = ? AND removed = 0", (source_id,)
    ).fetchone()
    if exists is None:
        raise KeyError(f"Fuente '{source_id}' no existe")

    if at is None:
        fetch = conn.execute(
            """
            SELECT id, ts FROM fetches
            WHERE source_id = ? AND ok = 1
            ORDER BY ts DESC, id DESC LIMIT 1
            """,
            (source_id,),
        ).fetchone()
    else:
        fetch = conn.execute(
            """
            SELECT id, ts FROM fetches
            WHERE source_id = ? AND ok = 1 AND ts <= ?
            ORDER BY ts DESC, id DESC LIMIT 1
            """,
            (source_id, _iso(at)),
        ).fetchone()
    if fetch is None:
        return None, []

    if at is None:
        rows = conn.execute(
            f"""
            SELECT {_ARTICLE_COLUMNS}, a.position AS front_position,
                   a.heading_level AS front_heading
            FROM articles ar
            LEFT JOIN appearances a
              ON a.article_id = ar.id AND a.fetch_id = ?
            WHERE ar.source_id = ? AND ar.last_seen = ?
            ORDER BY a.position IS NULL, a.position, ar.id
            """,
            (fetch["id"], source_id, fetch["ts"]),
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT {_ARTICLE_COLUMNS}, a.position AS front_position,
                   a.heading_level AS front_heading
            FROM articles ar
            LEFT JOIN appearances a
              ON a.article_id = ar.id AND a.fetch_id = ?
            WHERE ar.source_id = ?
              AND (
                a.fetch_id IS NOT NULL
                OR (
                  ar.first_seen <= ? AND ar.last_seen >= ?
                  AND NOT EXISTS (
                    SELECT 1 FROM appearances x WHERE x.article_id = ar.id
                  )
                )
              )
            ORDER BY a.position IS NULL, a.position, ar.id
            """,
            (fetch["id"], source_id, fetch["ts"], fetch["ts"]),
        ).fetchall()
    items = [
        (_article(row), row["front_position"], row["front_heading"])
        for row in rows
    ]
    return _parse_dt(fetch["ts"]), items


def save_snapshot(
    conn: sqlite3.Connection,
    slot: datetime,
    taken_at: datetime,
    stories: list[dict],
) -> int:
    """Guarda la foto de un hueco; si ya existe, devuelve su id sin tocarla."""
    slot_text = _slot_text(slot)
    existing = conn.execute(
        "SELECT id FROM front_snapshots WHERE slot = ?", (slot_text,)
    ).fetchone()
    if existing is not None:
        return existing["id"]

    data = zlib.compress(
        json.dumps(stories, ensure_ascii=False).encode("utf-8")
    )
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO front_snapshots (slot, taken_at, data)
            VALUES (?, ?, ?)
            """,
            (slot_text, _iso(taken_at), data),
        )
    return cursor.lastrowid


def has_snapshot(conn: sqlite3.Connection, slot: datetime) -> bool:
    """Indica si ya hay una foto para ese hueco."""
    row = conn.execute(
        "SELECT 1 FROM front_snapshots WHERE slot = ?", (_slot_text(slot),)
    ).fetchone()
    return row is not None


def list_snapshots(
    conn: sqlite3.Connection,
) -> list[tuple[int, datetime, datetime]]:
    """Fotos guardadas, de la más reciente a la más antigua."""
    rows = conn.execute(
        "SELECT id, slot, taken_at FROM front_snapshots "
        "ORDER BY slot DESC, id DESC"
    ).fetchall()
    return [
        (row["id"], _parse_dt(row["slot"]), _parse_dt(row["taken_at"]))
        for row in rows
    ]


def get_snapshot(
    conn: sqlite3.Connection, snapshot_id: int
) -> tuple[datetime, datetime, list[dict]]:
    """Foto concreta: hueco, momento en que se tomó y sus historias."""
    row = conn.execute(
        "SELECT slot, taken_at, data FROM front_snapshots WHERE id = ?",
        (snapshot_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"Foto {snapshot_id} no existe")
    stories = json.loads(zlib.decompress(row["data"]).decode("utf-8"))
    return _parse_dt(row["slot"]), _parse_dt(row["taken_at"]), stories


def articles_missing_page_meta(
    conn: sqlite3.Connection, limit: int
) -> list[models.Article]:
    """Artículos a los que falta firma o imagen sin comprobar, recientes primero."""
    rows = conn.execute(
        f"""
        SELECT {_ARTICLE_COLUMNS} FROM articles
        WHERE (author IS NULL AND author_checked = 0)
           OR image_checked = 0
        ORDER BY first_seen DESC, id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [_article(row) for row in rows]


def set_page_meta(
    conn: sqlite3.Connection,
    article_id: int,
    author: str | None,
    image: str | None,
) -> None:
    """Guarda firma e imagen (si se conocen) y marca ambos datos comprobados."""
    with conn:
        conn.execute(
            """
            UPDATE articles SET
              author = COALESCE(author, ?),
              image = COALESCE(?, image),
              author_checked = 1,
              image_checked = 1
            WHERE id = ?
            """,
            (author, image, article_id),
        )


def generic_images(
    conn: sqlite3.Connection, min_articles: int, days: int
) -> set[str]:
    """Imágenes que se repiten en varios artículos distintos recientes.

    Una imagen es genérica si aparece en al menos `min_articles` artículos con
    URL distinta vistos en los últimos `days` días. Con `min_articles <= 0` el
    filtro está apagado.
    """
    if min_articles <= 0:
        return set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = conn.execute(
        """
        SELECT image FROM articles
        WHERE image IS NOT NULL AND last_seen >= ?
        GROUP BY image
        HAVING COUNT(DISTINCT url) >= ?
        """,
        (_iso(cutoff), min_articles),
    ).fetchall()
    return {row["image"] for row in rows}


def pending_enrichment(
    conn: sqlite3.Connection, limit: int, max_attempts: int
) -> list[models.Article]:
    """Artículos sin etiquetar que aún no agotaron sus intentos."""
    rows = conn.execute(
        f"""
        SELECT {_ARTICLE_COLUMNS} FROM articles
        WHERE tagged = 0 AND tag_attempts < ?
        ORDER BY first_seen ASC, id ASC
        LIMIT ?
        """,
        (max_attempts, limit),
    ).fetchall()
    return [_article(row) for row in rows]


def save_enrichment(
    conn: sqlite3.Connection, items: Sequence[models.Enrichment]
) -> None:
    """Marca artículos como etiquetados con sus datos de enriquecimiento."""
    with conn:
        for item in items:
            conn.execute(
                """
                UPDATE articles SET
                  topic = ?, subtopic = ?, entities = ?, kind = ?, scope = ?,
                  embedding = ?, tagged = 1
                WHERE id = ?
                """,
                (
                    item.topic,
                    item.subtopic,
                    json.dumps(list(item.entities), ensure_ascii=False),
                    item.kind,
                    item.scope,
                    models.vec_to_blob(item.embedding),
                    item.article_id,
                ),
            )


def mark_enrichment_failed(
    conn: sqlite3.Connection, article_ids: Sequence[int]
) -> None:
    """Suma un intento fallido a cada artículo."""
    if not article_ids:
        return
    placeholders = ", ".join("?" for _ in article_ids)
    with conn:
        conn.execute(
            f"UPDATE articles SET tag_attempts = tag_attempts + 1 "
            f"WHERE id IN ({placeholders})",
            tuple(article_ids),
        )


def articles_by_ids(
    conn: sqlite3.Connection, ids: Sequence[int]
) -> list[models.Article]:
    """Devuelve los artículos pedidos, conservando el orden de los ids."""
    if not ids:
        return []
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT {_ARTICLE_COLUMNS} FROM articles WHERE id IN ({placeholders})",
        tuple(ids),
    ).fetchall()
    by_id = {row["id"]: _article(row) for row in rows}
    return [by_id[article_id] for article_id in ids if article_id in by_id]


def unclustered(conn: sqlite3.Connection, limit: int) -> list[models.Article]:
    """Artículos etiquetados, con embedding y sin historia."""
    rows = conn.execute(
        f"""
        SELECT {_ARTICLE_COLUMNS} FROM articles
        WHERE tagged = 1 AND embedding IS NOT NULL AND story_id IS NULL
        ORDER BY first_seen ASC, id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [_article(row) for row in rows]


def recent_stories(conn: sqlite3.Connection, since: datetime) -> list[models.StoryRef]:
    """Historias actualizadas desde una fecha."""
    rows = conn.execute(
        f"""
        SELECT {_STORY_COLUMNS} FROM stories
        WHERE updated_at >= ?
        ORDER BY updated_at DESC, id DESC
        """,
        (_iso(since),),
    ).fetchall()
    return [
        models.StoryRef(
            id=row["id"],
            title=row["title"],
            centroid=models.blob_to_vec(row["centroid"]),
            updated_at=_parse_dt(row["updated_at"]),
        )
        for row in rows
    ]


def create_story(conn: sqlite3.Connection, article: models.Article) -> int:
    """Crea una historia con el artículo indicado como primer miembro."""
    if article.embedding is None:
        raise ValueError(
            f"Artículo {article.id} sin embedding: etiquétalo antes de agruparlo"
        )

    first_seen = _iso(article.first_seen)
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO stories (title, centroid, n_articles, first_seen, updated_at)
            VALUES (?, ?, 1, ?, ?)
            """,
            (
                article.title,
                models.vec_to_blob(article.embedding),
                first_seen,
                first_seen,
            ),
        )
        story_id = cursor.lastrowid
        conn.execute(
            "UPDATE articles SET story_id = ? WHERE id = ?",
            (story_id, article.id),
        )
    return story_id


def assign_story(
    conn: sqlite3.Connection, article_id: int, story_id: int
) -> None:
    """Añade un artículo a una historia y recalcula las historias afectadas."""
    with conn:
        story = conn.execute(
            "SELECT updated_at FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
        if story is None:
            raise KeyError(f"Historia {story_id} no existe")

        article = conn.execute(
            "SELECT first_seen, story_id FROM articles WHERE id = ?", (article_id,)
        ).fetchone()
        if article is None:
            raise KeyError(f"Artículo {article_id} no existe")

        previous_story_id = article["story_id"]
        conn.execute(
            "UPDATE articles SET story_id = ? WHERE id = ?",
            (story_id, article_id),
        )

        updated_at = max(
            _parse_dt(story["updated_at"]), _parse_dt(article["first_seen"])
        )
        _recompute_story(conn, story_id, updated_at)

        if previous_story_id is not None and previous_story_id != story_id:
            remaining = conn.execute(
                "SELECT COUNT(*) AS n FROM articles WHERE story_id = ?",
                (previous_story_id,),
            ).fetchone()["n"]
            if remaining == 0:
                conn.execute(
                    "DELETE FROM stories WHERE id = ?", (previous_story_id,)
                )
            else:
                old = conn.execute(
                    "SELECT updated_at FROM stories WHERE id = ?",
                    (previous_story_id,),
                ).fetchone()
                _recompute_story(
                    conn, previous_story_id, _parse_dt(old["updated_at"])
                )


def story_headlines(
    conn: sqlite3.Connection, story_ids: Sequence[int], per_story: int
) -> dict[int, list[str]]:
    """Hasta per_story titulares distintos de cada historia, los primeros vistos."""
    ids = sorted(set(story_ids))
    if not ids or per_story <= 0:
        return {}
    placeholders = ",".join("?" * len(ids))
    rows = conn.execute(
        f"""
        SELECT story_id, title FROM articles
        WHERE story_id IN ({placeholders})
        ORDER BY story_id, first_seen, id
        """,
        ids,
    ).fetchall()
    headlines: dict[int, list[str]] = {}
    for row in rows:
        titles = headlines.setdefault(row["story_id"], [])
        if len(titles) < per_story and row["title"] not in titles:
            titles.append(row["title"])
    return headlines


def merge_rejections(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """Pares de historias que DeepSeek ya descartó como duplicadas."""
    rows = conn.execute(
        "SELECT story_a, story_b FROM story_merge_rejections"
    ).fetchall()
    return {(row["story_a"], row["story_b"]) for row in rows}


def reject_merge(conn: sqlite3.Connection, a: int, b: int) -> None:
    """Guarda que un par de historias no es el mismo hecho."""
    story_a, story_b = sorted((a, b))
    with conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO story_merge_rejections
              (story_a, story_b, created_at)
            VALUES (?, ?, ?)
            """,
            (story_a, story_b, _iso(datetime.now(timezone.utc))),
        )


def merge_stories(
    conn: sqlite3.Connection, keep_id: int, drop_id: int
) -> None:
    """Une dos historias en `keep_id` y borra la descartada."""
    if keep_id == drop_id:
        raise ValueError("No se puede fusionar una historia consigo misma")

    with conn:
        keep = conn.execute(
            "SELECT first_seen, updated_at FROM stories WHERE id = ?",
            (keep_id,),
        ).fetchone()
        if keep is None:
            raise KeyError(f"Historia {keep_id} no existe")
        drop = conn.execute(
            "SELECT first_seen, updated_at FROM stories WHERE id = ?",
            (drop_id,),
        ).fetchone()
        if drop is None:
            raise KeyError(f"Historia {drop_id} no existe")

        first_seen = min(
            _parse_dt(keep["first_seen"]), _parse_dt(drop["first_seen"])
        )
        updated_at = max(
            _parse_dt(keep["updated_at"]), _parse_dt(drop["updated_at"])
        )
        conn.execute(
            "UPDATE articles SET story_id = ? WHERE story_id = ?",
            (keep_id, drop_id),
        )
        conn.execute(
            "UPDATE stories SET first_seen = ? WHERE id = ?",
            (_iso(first_seen), keep_id),
        )
        _recompute_story(conn, keep_id, updated_at)
        conn.execute("DELETE FROM stories WHERE id = ?", (drop_id,))
        conn.execute(
            "DELETE FROM story_merge_rejections "
            "WHERE story_a = ? OR story_b = ?",
            (drop_id, drop_id),
        )


def stories_for_feed(
    conn: sqlite3.Connection,
    since: datetime,
    categories: set[str] | None,
    story_ids: set[int] | None,
) -> list[models.StoryBundle]:
    """Historias recientes, filtradas por categoría y por ids."""
    conditions = ["updated_at >= ?"]
    params: list[object] = [_iso(since)]

    if story_ids is not None:
        if not story_ids:
            return []
        placeholders = ", ".join("?" for _ in story_ids)
        conditions.append(f"id IN ({placeholders})")
        params.extend(story_ids)

    if categories is not None:
        if not categories:
            return []
        placeholders = ", ".join("?" for _ in categories)
        conditions.append(
            """
            EXISTS (
              SELECT 1 FROM articles a
              JOIN sources s ON s.id = a.source_id
              WHERE a.story_id = stories.id
                AND s.enabled = 1
                AND s.category IN (%s)
            )
            """
            % placeholders
        )
        params.extend(categories)

    rows = conn.execute(
        f"""
        SELECT {_STORY_COLUMNS} FROM stories
        WHERE {' AND '.join(conditions)}
        ORDER BY updated_at DESC, id DESC
        """,
        params,
    ).fetchall()
    return [_build_bundle(conn, row) for row in rows]


def story_detail(conn: sqlite3.Connection, story_id: int) -> models.StoryBundle:
    """Devuelve una historia con todos sus artículos y apariencias."""
    row = conn.execute(
        f"SELECT {_STORY_COLUMNS} FROM stories WHERE id = ?", (story_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Historia {story_id} no existe")
    return _build_bundle(conn, row)


def opinion_candidates(
    conn: sqlite3.Connection, since: datetime
) -> list[tuple[models.Article, int | None]]:
    """Artículos de opinión de medios activos vistos desde `since`.

    Devuelve cada artículo con su mejor posición en la portada de su medio
    dentro de la ventana, o `None` si solo apareció en el RSS. El filtro de
    SQL es aproximado; `opinion.is_opinion` lo afina en Python.
    """
    rows = conn.execute(
        """
        SELECT ar.*,
               MIN(
                 CASE WHEN f.ok = 1 AND f.ts >= ? THEN a.position END
               ) AS best_position
        FROM articles ar
        JOIN sources s ON s.id = ar.source_id
        LEFT JOIN appearances a ON a.article_id = ar.id
        LEFT JOIN fetches f ON f.id = a.fetch_id
        WHERE ar.first_seen >= ?
          AND s.enabled = 1
          AND (
            ar.kind = 'opinion'
            OR ar.url LIKE '%/opinion/%'
            OR lower(ar.section) LIKE 'opini%'
          )
        GROUP BY ar.id
        ORDER BY ar.first_seen DESC, ar.id DESC
        """,
        (_iso(since), _iso(since)),
    ).fetchall()
    return [(_article(row), row["best_position"]) for row in rows]


def search(conn: sqlite3.Connection, q: str, limit: int) -> list[models.Article]:
    """Busca en título y resumen con FTS5, de lo más reciente a lo más antiguo."""
    terms = q.split()
    if not terms:
        return []
    escaped = " ".join('"' + term.replace('"', '""') + '"' for term in terms)
    rows = conn.execute(
        """
        SELECT a.*
        FROM articles_fts
        JOIN articles a ON a.id = articles_fts.rowid
        WHERE articles_fts MATCH ?
        ORDER BY COALESCE(a.published_at, a.first_seen) DESC, a.id DESC
        LIMIT ?
        """,
        (escaped, limit),
    ).fetchall()
    return [_article(row) for row in rows]


def source_status(conn: sqlite3.Connection) -> list[models.SourceStatus]:
    """Estado de recogida de cada fuente."""
    sources = conn.execute(
        "SELECT * FROM sources WHERE removed = 0"
    ).fetchall()
    sources.sort(key=lambda row: (models.sort_key(row["name"]), row["id"]))
    result: list[models.SourceStatus] = []
    for source in sources:
        last = conn.execute(
            """
            SELECT ts, error, n_items FROM fetches
            WHERE source_id = ?
            ORDER BY ts DESC, id DESC LIMIT 1
            """,
            (source["id"],),
        ).fetchone()
        last_ok = conn.execute(
            """
            SELECT ts FROM fetches
            WHERE source_id = ? AND ok = 1
            ORDER BY ts DESC, id DESC LIMIT 1
            """,
            (source["id"],),
        ).fetchone()
        result.append(
            models.SourceStatus(
                source_id=source["id"],
                name=source["name"],
                enabled=bool(source["enabled"]),
                last_attempt=_parse_dt(last["ts"]) if last else None,
                last_ok=_parse_dt(last_ok["ts"]) if last_ok else None,
                last_error=last["error"] if last else None,
                last_items=last["n_items"] if last else 0,
            )
        )
    return result


def pending_count(conn: sqlite3.Connection) -> int:
    """Artículos pendientes de etiquetar con intentos disponibles."""
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM articles "
        "WHERE tagged = 0 AND tag_attempts < ?",
        (_PENDING_MAX_ATTEMPTS,),
    ).fetchone()
    return row["n"]


def purge(conn: sqlite3.Connection, before: datetime) -> int:
    """Vacía el vector de los artículos antiguos y devuelve cuántos vació.

    Los artículos, historias, apariencias y recogidas se conservan: la
    hemeroteca es también el archivo de portadas. El vector solo se usa para
    agrupar (ventana de horas) y calcular el interés (ventana de 60 días), así
    que a partir de ahí se tira para ahorrar sus ~16 KB por artículo. El
    consumo de IA de más de 400 días sí se borra.
    """
    before_text = _iso(before)
    usage_cutoff = _iso(
        datetime.now(timezone.utc) - timedelta(days=_USAGE_RETENTION_DAYS)
    )
    with conn:
        cursor = conn.execute(
            """
            UPDATE articles SET embedding = NULL
            WHERE first_seen < ? AND embedding IS NOT NULL
            """,
            (before_text,),
        )
        cleared = cursor.rowcount
        conn.execute("DELETE FROM ai_usage WHERE ts < ?", (usage_cutoff,))
    return cleared


def get_ai_config(conn: sqlite3.Connection) -> models.AIConfigRow | None:
    """Configuración de IA guardada desde la web, o `None` si no hay."""
    row = conn.execute(
        """
        SELECT chat_provider, chat_model, embed_provider,
               monthly_budget_usd, updated_at
        FROM ai_config WHERE id = 1
        """
    ).fetchone()
    if row is None:
        return None
    return models.AIConfigRow(
        chat_provider=row["chat_provider"],
        chat_model=row["chat_model"],
        embed_provider=row["embed_provider"],
        monthly_budget_usd=row["monthly_budget_usd"],
        updated_at=_parse_dt(row["updated_at"]),
    )


def save_ai_config(
    conn: sqlite3.Connection,
    chat_provider: str,
    chat_model: str,
    embed_provider: str,
    monthly_budget_usd: float | None,
    now: datetime,
) -> None:
    """Guarda (o sustituye) la configuración del motor de IA."""
    with conn:
        conn.execute(
            """
            INSERT INTO ai_config
              (id, chat_provider, chat_model, embed_provider,
               monthly_budget_usd, updated_at)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              chat_provider = excluded.chat_provider,
              chat_model = excluded.chat_model,
              embed_provider = excluded.embed_provider,
              monthly_budget_usd = excluded.monthly_budget_usd,
              updated_at = excluded.updated_at
            """,
            (
                chat_provider,
                chat_model,
                embed_provider,
                monthly_budget_usd,
                _iso(now),
            ),
        )


def get_ai_keys(conn: sqlite3.Connection) -> dict[str, str]:
    """Claves de IA guardadas desde la web, por proveedor, ya descifradas."""
    rows = conn.execute("SELECT provider, api_key FROM ai_keys").fetchall()
    box = secret_box(conn)
    return {
        row["provider"]: box.decrypt(row["api_key"], row["provider"])
        for row in rows
    }


def get_ai_key(conn: sqlite3.Connection, provider: str) -> str | None:
    """Clave de IA guardada desde la web para un proveedor, ya descifrada."""
    row = conn.execute(
        "SELECT api_key FROM ai_keys WHERE provider = ?", (provider,)
    ).fetchone()
    if row is None:
        return None
    return secret_box(conn).decrypt(row["api_key"], provider)


def save_ai_key(
    conn: sqlite3.Connection, provider: str, api_key: str, now: datetime
) -> None:
    """Guarda (o sustituye) la clave de un proveedor, ya cifrada."""
    encrypted = secret_box(conn).encrypt(api_key, provider)
    with conn:
        conn.execute(
            """
            INSERT INTO ai_keys (provider, api_key, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
              api_key = excluded.api_key,
              updated_at = excluded.updated_at
            """,
            (provider, encrypted, _iso(now)),
        )


def delete_ai_key(conn: sqlite3.Connection, provider: str) -> bool:
    """Borra la clave web de un proveedor; devuelve si había alguna."""
    with conn:
        cursor = conn.execute(
            "DELETE FROM ai_keys WHERE provider = ?", (provider,)
        )
    return cursor.rowcount > 0


def _source_row(row: sqlite3.Row) -> models.SourceRow:
    return models.SourceRow(
        id=row["id"],
        name=row["name"],
        category=row["category"],
        home_url=row["home_url"],
        rss_urls=tuple(json.loads(row["rss_urls"])),
        scrape_home=bool(row["scrape_home"]),
        selector=row["selector"],
        enabled=bool(row["enabled"]),
        cadence_min=row["cadence_min"],
        origin=row["origin"],
        removed=bool(row["removed"]),
    )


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


def _build_bundle(
    conn: sqlite3.Connection, story: sqlite3.Row
) -> models.StoryBundle:
    rows = conn.execute(
        f"""
        SELECT {_ARTICLE_COLUMNS} FROM articles
        WHERE story_id = ?
        ORDER BY first_seen ASC, id ASC
        """,
        (story["id"],),
    ).fetchall()
    articles = [_article(row) for row in rows]

    latest_ok: dict[str, int | None] = {}
    appearances: dict[int, models.Appearance] = {}
    for article in articles:
        if article.source_id not in latest_ok:
            latest_ok[article.source_id] = _latest_ok_fetch_id(
                conn, article.source_id
            )
        fetch_id = latest_ok[article.source_id]
        if fetch_id is None:
            continue
        appearance = conn.execute(
            """
            SELECT position, heading_level FROM appearances
            WHERE fetch_id = ? AND article_id = ?
            """,
            (fetch_id, article.id),
        ).fetchone()
        if appearance is not None:
            appearances[article.id] = models.Appearance(
                article_id=article.id,
                source_id=article.source_id,
                position=appearance["position"],
                heading_level=appearance["heading_level"],
            )

    articles.sort(key=lambda article: _feed_sort_key(article, appearances))
    ordered_appearances = tuple(
        appearances[article.id]
        for article in articles
        if article.id in appearances
    )

    source_ids = {article.source_id for article in articles}
    source_names: dict[str, str] = {}
    if source_ids:
        placeholders = ", ".join("?" for _ in source_ids)
        name_rows = conn.execute(
            f"SELECT id, name FROM sources WHERE id IN ({placeholders})",
            tuple(source_ids),
        ).fetchall()
        source_names = {row["id"]: row["name"] for row in name_rows}

    title = articles[0].title if articles else story["title"]
    return models.StoryBundle(
        id=story["id"],
        title=title,
        first_seen=_parse_dt(story["first_seen"]),
        updated_at=_parse_dt(story["updated_at"]),
        articles=tuple(articles),
        appearances=ordered_appearances,
        source_names=source_names,
    )


def _latest_ok_fetch_id(
    conn: sqlite3.Connection, source_id: str
) -> int | None:
    row = conn.execute(
        """
        SELECT id FROM fetches
        WHERE source_id = ? AND ok = 1
        ORDER BY ts DESC, id DESC LIMIT 1
        """,
        (source_id,),
    ).fetchone()
    return row["id"] if row is not None else None


def _feed_sort_key(
    article: models.Article, appearances: dict[int, models.Appearance]
) -> tuple[bool, int, datetime, int]:
    appearance = appearances.get(article.id)
    position = appearance.position if appearance is not None else None
    if position is None:
        return (True, 0, article.first_seen, article.id)
    return (False, position, article.first_seen, article.id)


def _recompute_story(
    conn: sqlite3.Connection, story_id: int, updated_at: datetime
) -> None:
    """Recalcula centroide y número de artículos de una historia."""
    rows = conn.execute(
        "SELECT embedding FROM articles WHERE story_id = ?", (story_id,)
    ).fetchall()
    vectors = [
        models.blob_to_vec(row["embedding"])
        for row in rows
        if row["embedding"] is not None
    ]
    if not vectors:
        raise ValueError(
            f"Historia {story_id} sin artículos con embedding: "
            "no se puede recalcular el centroide"
        )
    conn.execute(
        """
        UPDATE stories SET centroid = ?, n_articles = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            models.vec_to_blob(_normalized_mean(vectors)),
            len(rows),
            _iso(updated_at),
            story_id,
        ),
    )


def _normalized_mean(vectors: Sequence[np.ndarray]) -> np.ndarray:
    centroid = np.mean(np.stack(vectors), axis=0)
    norm = float(np.linalg.norm(centroid))
    if norm > 0:
        centroid = centroid / norm
    return centroid


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()


def _slot_text(value: datetime) -> str:
    """Hueco de foto en ISO con la zona de Madrid."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(models.TZ).isoformat()


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None
