"""Esquema SQLite y acceso a los datos de noticias.

Las fechas se guardan como texto ISO 8601 UTC; los vectores, como float32
little-endian; `entities` y `rss_urls`, como listas JSON.
"""

import json
import logging
import sqlite3
import zlib
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from . import models, opinion_kinds, secretbox

_LOGGER = logging.getLogger(__name__)

SecretBoxError = secretbox.SecretBoxError

_SCHEMA_VERSION = 1
_PENDING_MAX_ATTEMPTS = 3
_USAGE_RETENTION_DAYS = 400
_BUSY_TIMEOUT_MS = 5000
# Tope de variables de una consulta IN de SQLite.
_BATCH_SIZE = 500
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

# Tablas añadidas el 16/12/2026: textos completos extraídos y redacciones propias.
_ARTICLE_TEXTS_DDL = """
CREATE TABLE IF NOT EXISTS article_texts (
  article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
  blocks_json TEXT NOT NULL,
  text_hash TEXT NOT NULL,
  method TEXT,
  warnings_json TEXT NOT NULL,
  extracted_at TEXT NOT NULL,
  error TEXT,
  headline TEXT,
  standfirst TEXT
);
"""

_STORY_REDACTIONS_DDL = """
CREATE TABLE IF NOT EXISTS story_redactions (
  story_id INTEGER PRIMARY KEY REFERENCES stories(id) ON DELETE CASCADE,
  state TEXT NOT NULL,
  headline TEXT,
  standfirst TEXT,
  paragraphs_json TEXT,
  model TEXT,
  prompt_hash TEXT NOT NULL,
  input_hash TEXT NOT NULL,
  warnings_json TEXT NOT NULL,
  created_at TEXT,
  updated_at TEXT NOT NULL,
  tried_at TEXT,
  error TEXT,
  source_count INTEGER NOT NULL DEFAULT 0,
  lead_source_id TEXT NOT NULL DEFAULT '',
  sources_json TEXT NOT NULL DEFAULT '[]',
  turn_text TEXT,
  turn_at TEXT,
  headline_vector BLOB
);
"""

_STORY_MOVEMENT_DDL = """
CREATE TABLE IF NOT EXISTS story_movement (
  story_id INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
  at TEXT NOT NULL,
  fronts INTEGER NOT NULL,
  PRIMARY KEY (story_id, at)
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

_USER_TABLES_DDL = _USERS_DDL + _SESSIONS_DDL + _USER_SETTINGS_DDL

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

# Índice añadido el 04/12/2026: las apariciones también se buscan por artículo.
_APPEARANCES_ARTICLE_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS appearances_article ON appearances(article_id);
"""

# Índice parcial añadido el 23/12/2026: editoriales por fecha de llegada.
_EDITORIAL_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS articles_editorial
  ON articles(editorial, first_seen DESC, id DESC) WHERE editorial = 1;
"""

# Tabla añadida el 13/12/2026: historial de titulares por artículo y vía.
_ARTICLE_TITLES_DDL = """
CREATE TABLE IF NOT EXISTS article_titles (
  id INTEGER PRIMARY KEY,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  origin TEXT NOT NULL,
  seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS article_titles_article ON article_titles(article_id);
CREATE INDEX IF NOT EXISTS article_titles_seen ON article_titles(seen_at);
"""

# Tabla añadida el 13/12/2026: clientes con acceso a la API pública.
_API_CLIENTS_DDL = """
CREATE TABLE IF NOT EXISTS api_clients (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  purpose TEXT NOT NULL,
  status TEXT NOT NULL,
  key_hash TEXT UNIQUE,
  key_hint TEXT,
  created_at TEXT NOT NULL,
  decided_at TEXT,
  last_used_at TEXT,
  requests INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS api_clients_status ON api_clients(status);
"""

# Tabla añadida el 13/12/2026: resúmenes semanales guardados como foto fija.
_WEEKLY_DIGESTS_DDL = """
CREATE TABLE IF NOT EXISTS weekly_digests (
  id INTEGER PRIMARY KEY,
  day TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  items TEXT NOT NULL
);
"""

# Tablas añadidas el 13/12/2026: credenciales y cola del bot de X.
_XBOT_DDL = """
CREATE TABLE IF NOT EXISTS x_config (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  api_key TEXT,
  api_secret TEXT,
  access_token TEXT,
  access_secret TEXT,
  daily_limit INTEGER NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS x_queue (
  id INTEGER PRIMARY KEY,
  text TEXT NOT NULL,
  url TEXT,
  origin TEXT NOT NULL,
  created_at TEXT NOT NULL,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  sent_at TEXT,
  error TEXT,
  tweet_id TEXT,
  image BLOB
);
CREATE INDEX IF NOT EXISTS x_queue_status ON x_queue(status, created_at);
CREATE TABLE IF NOT EXISTS x_story_articles (
  article_id INTEGER PRIMARY KEY,
  posted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS x_front_articles (
  article_id INTEGER PRIMARY KEY,
  entered_at TEXT NOT NULL,
  seen_at TEXT NOT NULL
);
"""

# Tabla añadida el 05/12/2026: historial de ciclos con actividad del pipeline.
_CYCLES_DDL = """
CREATE TABLE IF NOT EXISTS cycles (
  id INTEGER PRIMARY KEY,
  started TEXT NOT NULL,
  finished TEXT NOT NULL,
  fetched INTEGER NOT NULL,
  failed INTEGER NOT NULL,
  new_articles INTEGER NOT NULL,
  tagged INTEGER NOT NULL,
  tag_failed INTEGER NOT NULL,
  new_stories INTEGER NOT NULL,
  joined INTEGER NOT NULL,
  asked_ai INTEGER NOT NULL,
  view_matches INTEGER NOT NULL,
  digest INTEGER NOT NULL,
  purged INTEGER NOT NULL,
  errors TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS cycles_started ON cycles(started);
"""

# Tablas y columnas añadidas el 05/12/2026: proxy de descarga y memoria del
# modo automático. Van aparte para crearlas también en bases existentes.
_PROXY_DDL = """
CREATE TABLE IF NOT EXISTS proxy_config (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  url TEXT NOT NULL,
  username TEXT,
  password TEXT,
  enabled INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proxy_health (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  last_ok_at TEXT,
  last_error_at TEXT,
  last_error TEXT,
  last_latency_ms INTEGER
);
CREATE TABLE IF NOT EXISTS source_proxy_state (
  source_id TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
  direct_fail_streak INTEGER NOT NULL DEFAULT 0,
  proxy_until TEXT
);
CREATE TABLE IF NOT EXISTS alert_state (
  key TEXT PRIMARY KEY,
  level TEXT NOT NULL,
  notified_at TEXT NOT NULL
);
"""

# Tablas añadidas el 24/12/2026: competiciones de vídeo (partidos y estado).
_VIDEOS_DDL = """
CREATE TABLE IF NOT EXISTS video_matches (
  competition TEXT NOT NULL,
  id TEXT NOT NULL,
  season TEXT NOT NULL,
  round INTEGER,
  kickoff TEXT NOT NULL,
  time_valid INTEGER NOT NULL,
  state TEXT NOT NULL,
  status TEXT NOT NULL,
  home_id TEXT NOT NULL,
  home_name TEXT NOT NULL,
  home_logo TEXT,
  away_id TEXT NOT NULL,
  away_name TEXT NOT NULL,
  away_logo TEXT,
  home_score INTEGER,
  away_score INTEGER,
  goals_json TEXT NOT NULL DEFAULT '[]',
  embed_id TEXT,
  link_id TEXT,
  video_tries INTEGER NOT NULL DEFAULT 0,
  video_next TEXT,
  news_json TEXT NOT NULL DEFAULT '[]',
  news_until TEXT,
  PRIMARY KEY (competition, id)
);
CREATE TABLE IF NOT EXISTS video_state (
  competition TEXT NOT NULL,
  job TEXT NOT NULL,
  attempted_at TEXT NOT NULL,
  ok INTEGER NOT NULL,
  payload_json TEXT,
  PRIMARY KEY (competition, job)
);
"""

# Tabla añadida el 23/12/2026: prioridad de las fotos de una historia.
_PHOTO_PRIORITY_DDL = """
CREATE TABLE IF NOT EXISTS photo_priority (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  entries TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

# Tablas añadidas el 23/12/2026: debates de opinión, columnas clasificadas y
# estado del último intento. Van aparte para crearlas también en bases viejas.
_OPINION_DEBATES_DDL = """
CREATE TABLE IF NOT EXISTS opinion_topics (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  question TEXT,
  yes_label TEXT,
  no_label TEXT,
  hidden INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS opinion_columns (
  article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
  topic_id INTEGER REFERENCES opinion_topics(id) ON DELETE SET NULL,
  stance TEXT,
  manual INTEGER NOT NULL DEFAULT 0,
  is_news INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS opinion_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  tried_at TEXT,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS opinion_columns_topic ON opinion_columns(topic_id);
"""

# Tablas añadidas el 26/12/2026: votos de «Tu criterio» y peso guardado.
# Los votos no tienen clave ajena: sobreviven a la historia.
_CRITERIA_DDL = """
CREATE TABLE IF NOT EXISTS criteria_votes (
  id INTEGER PRIMARY KEY,
  at TEXT,
  story_a INTEGER,
  story_b INTEGER,
  title_a TEXT,
  title_b TEXT,
  attention_a REAL,
  attention_b REAL,
  relevance_a REAL,
  relevance_b REAL,
  choice TEXT CHECK(choice IN ('a', 'b', 'igual'))
);
CREATE TABLE IF NOT EXISTS criteria_weight (
  id INTEGER PRIMARY KEY CHECK(id = 1),
  weight REAL,
  at TEXT
);
"""

_SCHEMA = _USER_TABLES_DDL + _MAIL_CONFIG_DDL + _AI_TABLES_DDL + """
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  home_url TEXT NOT NULL,
  rss_urls TEXT NOT NULL,
  wp_json_urls TEXT NOT NULL DEFAULT '[]',
  scrape_home INTEGER NOT NULL,
  selector TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  cadence_min INTEGER,
  origin TEXT NOT NULL DEFAULT 'config',
  removed INTEGER NOT NULL DEFAULT 0,
  proxy_mode TEXT NOT NULL DEFAULT 'auto',
  ideology TEXT
);
CREATE TABLE IF NOT EXISTS fetches (
  id INTEGER PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES sources(id),
  ts TEXT NOT NULL,
  ok INTEGER NOT NULL,
  error TEXT,
  n_items INTEGER NOT NULL,
  via_proxy INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS fetches_source_ts ON fetches(source_id, ts);
CREATE TABLE IF NOT EXISTS stories (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  centroid BLOB NOT NULL,
  n_articles INTEGER NOT NULL,
  first_seen TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  gen_title TEXT,
  gen_title_at TEXT,
  gen_title_sources INTEGER,
  gen_title_facts TEXT,
  gen_title_tried_at TEXT,
  relevance REAL,
  relevance_at TEXT,
  closed_at TEXT,
  is_fact INTEGER,
  mixed_at TEXT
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
  image_credit TEXT,
  image_checked INTEGER NOT NULL DEFAULT 0,
  editorial INTEGER NOT NULL DEFAULT 0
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
""" + _APPEARANCES_ARTICLE_INDEX_DDL + """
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
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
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
    "embedding, tag_attempts, story_id, author, image_credit"
)
# Igual que _ARTICLE_COLUMNS sin leer el vector (unos 16 KB por artículo).
_ARTICLE_COLUMNS_LIGHT = _ARTICLE_COLUMNS.replace("embedding,", "NULL AS embedding,")
_ARTICLE_COLUMNS_LIGHT_ALIASED = ", ".join(
    "NULL AS embedding" if column == "embedding" else f"a.{column}"
    for column in _ARTICLE_COLUMNS.split(", ")
)
_STORY_COLUMNS = (
    "id, title, centroid, n_articles, first_seen, updated_at, "
    "gen_title, gen_title_at, gen_title_sources, gen_title_facts, "
    "gen_title_tried_at, relevance, relevance_at"
)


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
    _ensure_editorial_index(conn)
    _migrate_digests(conn)
    _migrate_sources(conn)
    conn.executescript(_USER_TABLES_DDL)
    _migrate_ai_usage_provider(conn)
    _migrate_appearances_index(conn)
    conn.executescript(_FRONT_SNAPSHOTS_DDL)
    conn.executescript(_STORY_MERGE_REJECTIONS_DDL)
    conn.executescript(_ARTICLE_TEXTS_DDL)
    conn.executescript(_STORY_REDACTIONS_DDL)
    _migrate_story_redactions(conn)
    conn.executescript(_STORY_MOVEMENT_DDL)
    conn.executescript(_MAIL_CONFIG_DDL)
    conn.executescript(_AI_TABLES_DDL)
    conn.executescript(_CYCLES_DDL)
    conn.executescript(_ARTICLE_TITLES_DDL)
    conn.executescript(_API_CLIENTS_DDL)
    conn.executescript(_WEEKLY_DIGESTS_DDL)
    conn.executescript(_XBOT_DDL)
    _migrate_x_queue(conn)
    _migrate_stories(conn)
    _migrate_fetches(conn)
    conn.executescript(_PROXY_DDL)
    conn.executescript(_VIDEOS_DDL)
    conn.executescript(_PHOTO_PRIORITY_DDL)
    conn.executescript(_OPINION_DEBATES_DDL)
    conn.executescript(_CRITERIA_DDL)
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
    for table, id_column, value_columns in (
        ("ai_keys", "provider", ("api_key",)),
        ("mail_config", "id", ("app_password",)),
        ("proxy_config", "id", ("password",)),
        (
            "x_config",
            "id",
            ("api_key", "api_secret", "access_token", "access_secret"),
        ),
    ):
        for value_column in value_columns:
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


def _migrate_appearances_index(conn: sqlite3.Connection) -> None:
    """Crea el índice por artículo también en bases creadas antes.

    Las bases de prueba antiguas pueden no tener aún la tabla `appearances`;
    en ese caso no hay nada que indexar.
    """
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type = 'table' AND name = 'appearances'"
    ).fetchone()
    if exists is None:
        return
    conn.executescript(_APPEARANCES_ARTICLE_INDEX_DDL)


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
        if "wp_json_urls" not in columns:
            conn.execute(
                "ALTER TABLE sources ADD COLUMN wp_json_urls TEXT NOT NULL "
                "DEFAULT '[]'"
            )
        if "proxy_mode" not in columns:
            conn.execute(
                "ALTER TABLE sources ADD COLUMN proxy_mode TEXT NOT NULL "
                "DEFAULT 'auto'"
            )
        if "ideology" not in columns:
            conn.execute("ALTER TABLE sources ADD COLUMN ideology TEXT")


def _migrate_x_queue(conn: sqlite3.Connection) -> None:
    """Añade `image` a `x_queue` en bases creadas antes."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'x_queue'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(x_queue)").fetchall()
    }
    if "image" not in columns:
        with conn:
            conn.execute("ALTER TABLE x_queue ADD COLUMN image BLOB")


def _migrate_stories(conn: sqlite3.Connection) -> None:
    """Añade las columnas del titular generado y la nota a bases antiguas."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'stories'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(stories)").fetchall()
    }
    with conn:
        if "gen_title" not in columns:
            conn.execute("ALTER TABLE stories ADD COLUMN gen_title TEXT")
        if "gen_title_at" not in columns:
            conn.execute("ALTER TABLE stories ADD COLUMN gen_title_at TEXT")
        if "gen_title_sources" not in columns:
            conn.execute(
                "ALTER TABLE stories ADD COLUMN gen_title_sources INTEGER"
            )
        if "gen_title_facts" not in columns:
            conn.execute("ALTER TABLE stories ADD COLUMN gen_title_facts TEXT")
        if "gen_title_tried_at" not in columns:
            conn.execute(
                "ALTER TABLE stories ADD COLUMN gen_title_tried_at TEXT"
            )
        if "relevance" not in columns:
            conn.execute("ALTER TABLE stories ADD COLUMN relevance REAL")
        if "relevance_at" not in columns:
            conn.execute(
                "ALTER TABLE stories ADD COLUMN relevance_at TEXT"
            )
        if "closed_at" not in columns:
            conn.execute(
                "ALTER TABLE stories ADD COLUMN closed_at TEXT"
            )
        if "is_fact" not in columns:
            conn.execute("ALTER TABLE stories ADD COLUMN is_fact INTEGER")
        if "mixed_at" not in columns:
            conn.execute("ALTER TABLE stories ADD COLUMN mixed_at TEXT")


def _migrate_fetches(conn: sqlite3.Connection) -> None:
    """Añade `via_proxy` a `fetches` en bases creadas antes del 05/12/2026."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'fetches'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(fetches)").fetchall()
    }
    if "via_proxy" not in columns:
        with conn:
            conn.execute(
                "ALTER TABLE fetches ADD COLUMN via_proxy INTEGER NOT NULL "
                "DEFAULT 0"
            )


def _migrate_story_redactions(conn: sqlite3.Connection) -> None:
    """Añade las columnas de firma sustancial a `story_redactions`."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'story_redactions'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(story_redactions)"
        ).fetchall()
    }
    with conn:
        if "source_count" not in columns:
            conn.execute(
                "ALTER TABLE story_redactions ADD COLUMN source_count "
                "INTEGER NOT NULL DEFAULT 0"
            )
        if "lead_source_id" not in columns:
            conn.execute(
                "ALTER TABLE story_redactions ADD COLUMN lead_source_id "
                "TEXT NOT NULL DEFAULT ''"
            )
        if "sources_json" not in columns:
            conn.execute(
                "ALTER TABLE story_redactions ADD COLUMN sources_json "
                "TEXT NOT NULL DEFAULT '[]'"
            )
        if "turn_text" not in columns:
            conn.execute(
                "ALTER TABLE story_redactions ADD COLUMN turn_text TEXT"
            )
        if "turn_at" not in columns:
            conn.execute(
                "ALTER TABLE story_redactions ADD COLUMN turn_at TEXT"
            )
        if "headline_vector" not in columns:
            conn.execute(
                "ALTER TABLE story_redactions ADD COLUMN headline_vector BLOB"
            )


def _migrate_articles(conn: sqlite3.Connection) -> None:
    """Añade las columnas de firma, imagen y editorial a bases creadas antes."""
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
            columns.add("author")
        if "author_checked" not in columns:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN author_checked "
                "INTEGER NOT NULL DEFAULT 0"
            )
            columns.add("author_checked")
        if "image_credit" not in columns:
            conn.execute("ALTER TABLE articles ADD COLUMN image_credit TEXT")
            columns.add("image_credit")
        if "image_checked" not in columns:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN image_checked "
                "INTEGER NOT NULL DEFAULT 0"
            )
    if "editorial" not in columns:
        _add_editorial_column(conn)


def _add_editorial_column(conn: sqlite3.Connection) -> None:
    """Añade la columna `editorial` y marca lo ya descargado, todo o nada.

    `sqlite3` no abre transacción para un `ALTER TABLE`: sin el `BEGIN` explícito,
    un corte a mitad del relleno dejaría la columna puesta y sin marcar.
    """
    conn.commit()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(articles)").fetchall()
        }
        if "editorial" in columns:
            return
        conn.execute(
            "ALTER TABLE articles ADD COLUMN editorial "
            "INTEGER NOT NULL DEFAULT 0"
        )
        sources = conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'sources'"
        ).fetchone()
        # Las bases mínimas de las pruebas de migración no tienen todas las columnas.
        required = {"id", "source_id", "url", "title", "author", "section"}
        if sources is not None and required <= columns:
            _fill_editorial_marks(conn)


def _ensure_editorial_index(conn: sqlite3.Connection) -> None:
    """Crea el índice parcial de editoriales si la tabla ya tiene sus columnas."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'articles'"
    ).fetchone()
    if exists is None:
        return
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(articles)").fetchall()
    }
    if {"editorial", "first_seen"} <= columns:
        conn.executescript(_EDITORIAL_INDEX_DDL)


def _editorial_row(conn: sqlite3.Connection, where: str, params: Sequence[object]):
    return conn.execute(
        f"""
        SELECT ar.id, ar.source_id, ar.url, ar.title, ar.author, ar.section,
               ar.editorial, s.name AS source_name
        FROM articles ar
        LEFT JOIN sources s ON s.id = ar.source_id
        {where}
        """,
        params,
    ).fetchall()


def _is_editorial_row(row: sqlite3.Row) -> bool:
    article = SimpleNamespace(
        source_id=row["source_id"],
        url=row["url"],
        title=row["title"],
        author=row["author"],
        section=row["section"],
    )
    return opinion_kinds.is_editorial(article, row["source_name"])


def _fill_editorial_marks(conn: sqlite3.Connection) -> None:
    """Marca los editoriales de una base que acaba de recibir la columna."""
    for row in _editorial_row(conn, "", ()):
        if _is_editorial_row(row):
            conn.execute(
                "UPDATE articles SET editorial = 1 "
                "WHERE id = ? AND editorial = 0",
                (row["id"],),
            )


def _refresh_editorial(conn: sqlite3.Connection, article_id: int) -> None:
    """Guarda la marca editorial de un artículo si ha cambiado."""
    rows = _editorial_row(conn, "WHERE ar.id = ?", (article_id,))
    if not rows:
        return
    row = rows[0]
    value = 1 if _is_editorial_row(row) else 0
    if value != row["editorial"]:
        conn.execute(
            "UPDATE articles SET editorial = ? WHERE id = ?",
            (value, article_id),
        )


def _refresh_source_editorials(conn: sqlite3.Connection, source_id: str) -> None:
    """Recalcula las marcas editoriales de los artículos de un medio."""
    updates = []
    for row in _editorial_row(conn, "WHERE ar.source_id = ?", (source_id,)):
        value = 1 if _is_editorial_row(row) else 0
        if value != row["editorial"]:
            updates.append((value, row["id"]))
    if updates:
        conn.executemany(
            "UPDATE articles SET editorial = ? WHERE id = ?", updates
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
            json.dumps(
                list(getattr(source, "wp_json_urls", ())), ensure_ascii=False
            ),
            1 if source.scrape_home else 0,
            source.selector,
        )
        for source in sources
    ]
    with conn:
        conn.executemany(
            """
            INSERT INTO sources
              (id, name, category, home_url, rss_urls, wp_json_urls,
               scrape_home, selector)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              name = excluded.name,
              category = excluded.category,
              home_url = excluded.home_url,
              rss_urls = excluded.rss_urls,
              wp_json_urls = excluded.wp_json_urls,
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
        json.dumps(
            list(getattr(source, "wp_json_urls", ())), ensure_ascii=False
        ),
        1 if source.scrape_home else 0,
        source.selector,
    )
    with conn:
        if row is None:
            conn.execute(
                """
                INSERT INTO sources
                  (id, name, category, home_url, rss_urls, wp_json_urls,
                   scrape_home, selector, enabled, origin, removed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'panel', 0)
                """,
                (source.id, *values),
            )
        else:
            conn.execute(
                """
                UPDATE sources SET
                  name = ?, category = ?, home_url = ?, rss_urls = ?,
                  wp_json_urls = ?, scrape_home = ?, selector = ?,
                  enabled = 1, origin = 'panel', removed = 0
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


def active_session_user_ids(
    conn: sqlite3.Connection, now: datetime
) -> list[int]:
    """Cuentas con al menos una sesión vigente, sin repetir.

    Compara fechas parseadas, como `accounts.resolve_session`, porque las
    cadenas ISO pueden llevar husos distintos y no ordenan igual.
    """
    rows = conn.execute(
        "SELECT user_id, expires_at FROM sessions"
    ).fetchall()
    active: set[int] = set()
    for row in rows:
        expires = _parse_dt(row["expires_at"])
        if expires is not None and expires > now:
            active.add(row["user_id"])
    return sorted(active)


_UNSET = object()


def update_source(
    conn: sqlite3.Connection,
    source_id: str,
    enabled: bool | None,
    cadence_min: int | None,
    name: str | None = None,
    category: str | None = None,
    proxy_mode: str | None = None,
    ideology: object = _UNSET,
) -> models.SourceRow:
    """Cambia solo los campos indicados y devuelve la fila actualizada.

    `ideology` usa un centinela: `None` es un valor válido («sin asignar») y no
    debe confundirse con «no tocar».
    """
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
    if proxy_mode is not None:
        assignments.append("proxy_mode = ?")
        params.append(proxy_mode)
    if ideology is not _UNSET:
        assignments.append("ideology = ?")
        params.append(ideology)

    if assignments:
        params.append(source_id)
        with conn:
            conn.execute(
                f"UPDATE sources SET {', '.join(assignments)} WHERE id = ?",
                params,
            )
            if name is not None and name != row["name"]:
                _refresh_source_editorials(conn, source_id)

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


_QUOTE_MAP = str.maketrans(
    {
        "“": '"',
        "”": '"',
        "„": '"',
        "«": '"',
        "»": '"',
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
    }
)


def normalize_title(title: str) -> str:
    """Normaliza un titular para comparar versiones sin falsos cambios."""
    return " ".join(title.translate(_QUOTE_MAP).split()).strip().casefold()


def _record_title_version(
    conn: sqlite3.Connection,
    article_id: int,
    title: str,
    origin: str,
    seen_at: str,
) -> str | None:
    """Guarda la versión de un titular y dice si cambia el titular del artículo.

    La versión inicial es la más antigua del artículo; cada vía (portada o RSS)
    tiene su propia primera versión. Solo se cambia `articles.title` cuando la
    vía nueva coincide con la inicial, para que un artículo que salta de una vía
    a otra no «cambie» por sus dos titulares distintos.
    """
    rows = conn.execute(
        """
        SELECT title, origin FROM article_titles
        WHERE article_id = ?
        ORDER BY seen_at, id
        """,
        (article_id,),
    ).fetchall()
    if not rows:
        conn.execute(
            """
            INSERT INTO article_titles (article_id, title, origin, seen_at)
            VALUES (?, ?, ?, ?)
            """,
            (article_id, title, origin, seen_at),
        )
        return None

    initial_origin = rows[0]["origin"]
    last_same = next(
        (row for row in reversed(rows) if row["origin"] == origin), None
    )
    if last_same is None:
        conn.execute(
            """
            INSERT INTO article_titles (article_id, title, origin, seen_at)
            VALUES (?, ?, ?, ?)
            """,
            (article_id, title, origin, seen_at),
        )
        return None
    if normalize_title(last_same["title"]) == normalize_title(title):
        return None

    conn.execute(
        """
        INSERT INTO article_titles (article_id, title, origin, seen_at)
        VALUES (?, ?, ?, ?)
        """,
        (article_id, title, origin, seen_at),
    )
    return title if origin == initial_origin else None


def title_versions(
    conn: sqlite3.Connection, article_ids: Sequence[int]
) -> dict[int, list[dict]]:
    """Versiones del origen inicial de cada artículo, de la vieja a la nueva."""
    ids = sorted(set(article_ids))
    if not ids:
        return {}
    result: dict[int, list[dict]] = {article_id: [] for article_id in ids}
    grouped: dict[int, list[sqlite3.Row]] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT article_id, title, origin, seen_at FROM article_titles
            WHERE article_id IN ({placeholders})
            ORDER BY article_id, seen_at, id
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            grouped.setdefault(row["article_id"], []).append(row)
    for article_id, versions in grouped.items():
        initial_origin = versions[0]["origin"]
        result[article_id] = [
            {"title": row["title"], "seen_at": _parse_dt(row["seen_at"])}
            for row in versions
            if row["origin"] == initial_origin
        ]
    return result


def record_fetch(
    conn: sqlite3.Connection,
    source_id: str,
    outcome: models.FetchOutcome,
    now: datetime,
    via_proxy: bool | None = None,
) -> list[int]:
    """Guarda una recogida y sus artículos; devuelve los ids nuevos."""
    now_text = _iso(now)
    new_ids: list[int] = []
    proxied = outcome.via_proxy if via_proxy is None else via_proxy
    source_row = conn.execute(
        "SELECT name FROM sources WHERE id = ?", (source_id,)
    ).fetchone()
    source_name = source_row["name"] if source_row is not None else None

    with conn:
        cursor = conn.execute(
            """
            INSERT INTO fetches
              (source_id, ts, ok, error, n_items, via_proxy)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                source_id,
                now_text,
                1 if outcome.ok else 0,
                outcome.error,
                len(outcome.items),
                1 if proxied else 0,
            ),
        )
        fetch_id = cursor.lastrowid

        for item in outcome.items:
            origin = item.origin or "rss"
            existing = conn.execute(
                "SELECT id FROM articles WHERE url = ?", (item.url,)
            ).fetchone()
            if existing is None:
                cursor = conn.execute(
                    """
                    INSERT INTO articles
                      (source_id, url, title, summary, section, image,
                       published_at, first_seen, last_seen, author,
                       editorial)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        1
                        if opinion_kinds.is_editorial(item, source_name)
                        else 0,
                    ),
                )
                article_id = cursor.lastrowid
                new_ids.append(article_id)
                _record_title_version(
                    conn, article_id, item.title, origin, now_text
                )
            else:
                article_id = existing["id"]
                new_title = _record_title_version(
                    conn, article_id, item.title, origin, now_text
                )
                if new_title is not None:
                    conn.execute(
                        """
                        UPDATE articles SET
                          last_seen = ?,
                          title = ?,
                          summary = COALESCE(summary, ?),
                          image = COALESCE(image, ?),
                          published_at = COALESCE(published_at, ?),
                          author = COALESCE(author, ?)
                        WHERE id = ?
                        """,
                        (
                            now_text,
                            new_title,
                            item.summary,
                            item.image,
                            _iso(item.published_at)
                            if item.published_at
                            else None,
                            item.author,
                            article_id,
                        ),
                    )
                else:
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
                            _iso(item.published_at)
                            if item.published_at
                            else None,
                            item.author,
                            article_id,
                        ),
                    )
                _refresh_editorial(conn, article_id)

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


def save_weekly_digest(
    conn: sqlite3.Connection,
    day: date,
    created_at: datetime,
    items: Sequence[dict],
) -> int:
    """Guarda el resumen semanal de un domingo; si ya existe, no lo toca."""
    existing = conn.execute(
        "SELECT id FROM weekly_digests WHERE day = ?", (day.isoformat(),)
    ).fetchone()
    if existing is not None:
        return existing["id"]
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO weekly_digests (day, created_at, items)
            VALUES (?, ?, ?)
            """,
            (
                day.isoformat(),
                _iso(created_at),
                json.dumps(items, ensure_ascii=False),
            ),
        )
    return cursor.lastrowid


def weekly_days(conn: sqlite3.Connection) -> list[dict]:
    """Días con resumen semanal, del más reciente al más antiguo."""
    rows = conn.execute(
        "SELECT day, created_at FROM weekly_digests ORDER BY day DESC"
    ).fetchall()
    return [
        {
            "day": date.fromisoformat(row["day"]),
            "created_at": _parse_dt(row["created_at"]),
        }
        for row in rows
    ]


def latest_weekly_digest(conn: sqlite3.Connection) -> dict | None:
    """Último resumen semanal, con sus elementos, o `None` si no hay."""
    row = conn.execute(
        "SELECT day, created_at, items FROM weekly_digests "
        "ORDER BY day DESC LIMIT 1"
    ).fetchone()
    return _weekly_digest(row)


def weekly_digest_for_day(
    conn: sqlite3.Connection, day: date
) -> dict | None:
    """Resumen semanal de un día concreto, o `None` si no existe."""
    row = conn.execute(
        "SELECT day, created_at, items FROM weekly_digests WHERE day = ?",
        (day.isoformat(),),
    ).fetchone()
    return _weekly_digest(row)


def _weekly_digest(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "day": date.fromisoformat(row["day"]),
        "created_at": _parse_dt(row["created_at"]),
        "items": json.loads(row["items"]),
    }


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
    image_credit: str | None = None,
) -> None:
    """Guarda firma e imagen (si se conocen) y marca ambos datos comprobados.

    El crédito acompaña siempre a su imagen: si llega otra, sustituye al anterior.
    """
    with conn:
        conn.execute(
            """
            UPDATE articles SET
              author = COALESCE(author, ?),
              image_credit = CASE WHEN ? IS NULL THEN image_credit ELSE ? END,
              image = COALESCE(?, image),
              author_checked = 1,
              image_checked = 1
            WHERE id = ?
            """,
            (author, image, image_credit, image, article_id),
        )
        _refresh_editorial(conn, article_id)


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


def recent_members(
    conn: sqlite3.Connection, since: datetime
) -> list[models.StoryMember]:
    """Miembros recientes de historias abiertas, en orden de llegada."""
    rows = conn.execute(
        """
        SELECT a.id AS article_id, a.story_id, a.title, a.topic,
               a.first_seen, a.embedding
        FROM articles a
        JOIN stories s ON s.id = a.story_id
        WHERE s.closed_at IS NULL
          AND a.embedding IS NOT NULL
          AND a.first_seen >= ?
        ORDER BY a.first_seen ASC, a.id ASC
        """,
        (_iso(since),),
    ).fetchall()
    return [
        models.StoryMember(
            article_id=row["article_id"],
            story_id=row["story_id"],
            title=row["title"],
            topic=row["topic"],
            first_seen=_parse_dt(row["first_seen"]),
            embedding=models.blob_to_vec(row["embedding"]),
        )
        for row in rows
    ]


def close_stories(
    conn: sqlite3.Connection, story_ids: Sequence[int], now: datetime
) -> None:
    """Marca como cerradas las historias indicadas."""
    ids = list(story_ids)
    if not ids:
        return
    placeholders = ", ".join("?" for _ in ids)
    with conn:
        conn.execute(
            f"UPDATE stories SET closed_at = ? WHERE id IN ({placeholders})",
            (_iso(now), *ids),
        )


def retire_stories(
    conn: sqlite3.Connection, story_ids: Sequence[int], now: datetime
) -> None:
    """Retira historias mezcladas y las cierra si aún no lo estaban."""
    ids = list(story_ids)
    if not ids:
        return
    placeholders = ", ".join("?" for _ in ids)
    stamp = _iso(now)
    with conn:
        conn.execute(
            f"""
            UPDATE stories
            SET mixed_at = ?, closed_at = COALESCE(closed_at, ?)
            WHERE id IN ({placeholders})
            """,
            (stamp, stamp, *ids),
        )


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


def headline_candidates(
    conn: sqlite3.Connection, since: datetime, min_sources: int
) -> list[models.HeadlineCandidate]:
    """Historias recientes con medios suficientes y sus titulares por medio."""
    rows = conn.execute(
        f"""
        SELECT {_STORY_COLUMNS},
               (SELECT COUNT(DISTINCT a.source_id) FROM articles a
                WHERE a.story_id = stories.id) AS n_sources
        FROM stories
        WHERE updated_at >= ?
        ORDER BY updated_at DESC, id DESC
        """,
        (_iso(since),),
    ).fetchall()
    rows = [
        row for row in rows if row["n_sources"] >= min_sources
    ]
    if not rows:
        return []

    grouped = _headline_sources(conn, [row["id"] for row in rows])
    return [
        models.HeadlineCandidate(
            id=row["id"],
            n_sources=row["n_sources"],
            gen_title=row["gen_title"],
            gen_title_at=_parse_dt(row["gen_title_at"]),
            gen_title_sources=row["gen_title_sources"],
            gen_title_facts=tuple(
                json.loads(row["gen_title_facts"])
                if row["gen_title_facts"] is not None
                else ()
            ),
            gen_title_tried_at=_parse_dt(row["gen_title_tried_at"]),
            sources=tuple(grouped.get(row["id"], ())),
        )
        for row in rows
    ]


def _headline_sources(
    conn: sqlite3.Connection, story_ids: Sequence[int]
) -> dict[int, list[models.HeadlineSource]]:
    """Un titular por medio, el de mejor posición de la última portada."""
    articles_by_story: dict[int, list[models.Article]] = {
        story_id: [] for story_id in story_ids
    }
    for chunk in _chunks(story_ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT {_ARTICLE_COLUMNS_LIGHT} FROM articles
            WHERE story_id IN ({placeholders})
            ORDER BY story_id, first_seen, id
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            articles_by_story[row["story_id"]].append(_article(row))

    articles = [
        article
        for story_id in story_ids
        for article in articles_by_story[story_id]
    ]
    latest_ok = _latest_ok_fetch_ids(
        conn, {article.source_id for article in articles}
    )
    appearances = _appearance_rows(
        conn,
        {article.id: latest_ok.get(article.source_id) for article in articles},
    )
    names = _source_names(conn, {article.source_id for article in articles})

    best: dict[tuple[int, str], tuple[tuple, models.Article]] = {}
    for story_id in story_ids:
        for article in articles_by_story[story_id]:
            position = (appearances.get(article.id) or (None, None))[0]
            key = (
                position is None,
                position if position is not None else 0,
                article.first_seen,
                article.id,
            )
            current = best.get((story_id, article.source_id))
            if current is None or key < current[0]:
                best[(story_id, article.source_id)] = (key, article)

    grouped: dict[int, list[tuple[tuple, models.Article]]] = {}
    for (story_id, _source_id), (key, article) in best.items():
        grouped.setdefault(story_id, []).append((key, article))
    result: dict[int, list[models.HeadlineSource]] = {}
    for story_id, entries in grouped.items():
        entries.sort(key=lambda item: item[0])
        result[story_id] = [
            models.HeadlineSource(
                source_id=article.source_id,
                source_name=names.get(article.source_id, article.source_id),
                title=article.title,
            )
            for _key, article in entries
        ]
    return result


def save_generated_title(
    conn: sqlite3.Connection,
    story_id: int,
    title: str,
    now: datetime,
    n_sources: int,
    facts: Sequence[str],
) -> None:
    """Guarda el titular generado y marca el intento como correcto."""
    with conn:
        conn.execute(
            """
            UPDATE stories
            SET gen_title = ?, gen_title_at = ?, gen_title_sources = ?,
                gen_title_facts = ?, gen_title_tried_at = ?
            WHERE id = ?
            """,
            (
                title,
                _iso(now),
                n_sources,
                json.dumps(list(facts), ensure_ascii=False),
                _iso(now),
                story_id,
            ),
        )


def mark_headline_tried(
    conn: sqlite3.Connection, story_id: int, now: datetime
) -> None:
    """Anota un intento fallido para no repetirlo hasta pasar el intervalo."""
    with conn:
        conn.execute(
            "UPDATE stories SET gen_title_tried_at = ? WHERE id = ?",
            (_iso(now), story_id),
        )


def relevance_weight(conn: sqlite3.Connection) -> float | None:
    """Peso de la trascendencia guardado en «Tu criterio», o None."""
    row = conn.execute(
        "SELECT weight FROM criteria_weight WHERE id = 1"
    ).fetchone()
    if row is None or row["weight"] is None:
        return None
    return float(row["weight"])


def save_relevance(
    conn: sqlite3.Connection,
    notes: Mapping[int, float],
    now: datetime,
) -> None:
    """Guarda las notas de importancia de las historias en una transacción.

    Las historias que ya no existen se ignoran.
    """
    with conn:
        for story_id, note in notes.items():
            conn.execute(
                "UPDATE stories SET relevance = ?, relevance_at = ? "
                "WHERE id = ?",
                (float(note), _iso(now), story_id),
            )


def fact_marks(
    conn: sqlite3.Connection, story_ids: Sequence[int]
) -> dict[int, bool]:
    """Historias ya revisadas para la franja: ¿cuentan un hecho nuevo?"""
    ids = list(story_ids)
    if not ids:
        return {}
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT id, is_fact FROM stories WHERE id IN ({placeholders}) "
        "AND is_fact IS NOT NULL",
        tuple(ids),
    ).fetchall()
    return {row["id"]: bool(row["is_fact"]) for row in rows}


def save_fact_marks(
    conn: sqlite3.Connection, marks: Mapping[int, bool]
) -> None:
    """Guarda qué historias cuentan un hecho nuevo."""
    with conn:
        conn.executemany(
            "UPDATE stories SET is_fact = ? WHERE id = ?",
            [(int(mark), story_id) for story_id, mark in marks.items()],
        )


def merge_rejection_times(
    conn: sqlite3.Connection,
) -> dict[tuple[int, int], datetime]:
    """Pares de historias descartados y cuándo se descartaron."""
    rows = conn.execute(
        "SELECT story_a, story_b, created_at FROM story_merge_rejections"
    ).fetchall()
    return {
        (row["story_a"], row["story_b"]): _parse_dt(row["created_at"])
        for row in rows
    }


def merge_rejections(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """Pares de historias que DeepSeek ya descartó como duplicadas."""
    return set(merge_rejection_times(conn))


def reject_merge(
    conn: sqlite3.Connection,
    a: int,
    b: int,
    at: datetime | None = None,
) -> None:
    """Guarda que un par de historias no es el mismo hecho.

    Si el par ya estaba rechazado, actualiza la fecha: así un rechazo viejo
    no bloquea volver a preguntar cuando alguna de las historias cambia.
    """
    story_a, story_b = sorted((a, b))
    when = datetime.now(timezone.utc) if at is None else at
    with conn:
        conn.execute(
            """
            INSERT INTO story_merge_rejections
              (story_a, story_b, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(story_a, story_b) DO UPDATE
              SET created_at = excluded.created_at
            """,
            (story_a, story_b, _iso(when)),
        )


def article_text(
    conn: sqlite3.Connection, article_id: int
) -> models.ArticleText | None:
    """Texto extraído de un artículo, o None si no se ha intentado."""
    row = conn.execute(
        "SELECT * FROM article_texts WHERE article_id = ?", (article_id,)
    ).fetchone()
    return _article_text(row) if row is not None else None


def article_texts(
    conn: sqlite3.Connection, article_ids: Sequence[int]
) -> dict[int, models.ArticleText]:
    """Texto extraído de los artículos pedidos, en bloque."""
    ids = sorted(set(article_ids))
    if not ids:
        return {}
    result: dict[int, models.ArticleText] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT * FROM article_texts WHERE article_id IN ({placeholders})",
            tuple(chunk),
        ).fetchall()
        for row in rows:
            result[row["article_id"]] = _article_text(row)
    return result


def _article_text(row: sqlite3.Row) -> models.ArticleText:
    blocks = tuple(
        models.TextBlock(kind=str(item.get("kind") or "parrafo"), text=str(item.get("text") or ""))
        for item in json.loads(row["blocks_json"] or "[]")
        if isinstance(item, dict)
    )
    return models.ArticleText(
        article_id=row["article_id"],
        blocks=blocks,
        text_hash=row["text_hash"],
        method=row["method"],
        warnings=tuple(json.loads(row["warnings_json"] or "[]")),
        extracted_at=_parse_dt(row["extracted_at"]),
        error=row["error"],
        headline=row["headline"],
        standfirst=row["standfirst"],
    )


def save_article_text(
    conn: sqlite3.Connection,
    article_id: int,
    blocks: Sequence[models.TextBlock],
    text_hash: str,
    method: str | None,
    warnings: Sequence[str],
    now: datetime,
    headline: str | None = None,
    standfirst: str | None = None,
) -> None:
    """Guarda el texto extraído de un artículo."""
    with conn:
        conn.execute(
            """
            INSERT INTO article_texts
              (article_id, blocks_json, text_hash, method, warnings_json,
               extracted_at, error, headline, standfirst)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
            ON CONFLICT(article_id) DO UPDATE SET
              blocks_json = excluded.blocks_json,
              text_hash = excluded.text_hash,
              method = excluded.method,
              warnings_json = excluded.warnings_json,
              extracted_at = excluded.extracted_at,
              error = NULL,
              headline = excluded.headline,
              standfirst = excluded.standfirst
            """,
            (
                article_id,
                json.dumps(
                    [{"kind": block.kind, "text": block.text} for block in blocks],
                    ensure_ascii=False,
                ),
                text_hash,
                method,
                json.dumps(list(warnings), ensure_ascii=False),
                _iso(now),
                headline,
                standfirst,
            ),
        )


def mark_article_text_error(
    conn: sqlite3.Connection,
    article_id: int,
    error: str,
    warnings: Sequence[str],
    now: datetime,
) -> None:
    """Anota un fallo de extracción sin borrar un texto bueno anterior."""
    with conn:
        conn.execute(
            """
            INSERT INTO article_texts
              (article_id, blocks_json, text_hash, method, warnings_json,
               extracted_at, error)
            VALUES (?, '[]', '', NULL, ?, ?, ?)
            ON CONFLICT(article_id) DO UPDATE SET
              extracted_at = excluded.extracted_at,
              warnings_json = CASE
                WHEN article_texts.text_hash = '' THEN excluded.warnings_json
                ELSE article_texts.warnings_json
              END,
              error = excluded.error
            """,
            (
                article_id,
                json.dumps(list(warnings), ensure_ascii=False),
                _iso(now),
                error,
            ),
        )


def story_redaction(
    conn: sqlite3.Connection, story_id: int
) -> models.StoryRedaction | None:
    """Redacción propia de una historia, o None."""
    row = conn.execute(
        "SELECT * FROM story_redactions WHERE story_id = ?", (story_id,)
    ).fetchone()
    return _story_redaction(row) if row is not None else None


def story_redactions(
    conn: sqlite3.Connection, story_ids: Sequence[int]
) -> dict[int, models.StoryRedaction]:
    """Redacciones propias de varias historias, en bloque."""
    ids = sorted(set(story_ids))
    if not ids:
        return {}
    result: dict[int, models.StoryRedaction] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT * FROM story_redactions WHERE story_id IN ({placeholders})",
            tuple(chunk),
        ).fetchall()
        for row in rows:
            result[row["story_id"]] = _story_redaction(row)
    return result


def _story_redaction(row: sqlite3.Row) -> models.StoryRedaction:
    return models.StoryRedaction(
        story_id=row["story_id"],
        state=row["state"],
        headline=row["headline"],
        standfirst=row["standfirst"],
        paragraphs=tuple(json.loads(row["paragraphs_json"] or "[]")),
        model=row["model"],
        prompt_hash=row["prompt_hash"],
        input_hash=row["input_hash"],
        warnings=tuple(json.loads(row["warnings_json"] or "[]")),
        created_at=_parse_dt(row["created_at"]),
        updated_at=_parse_dt(row["updated_at"]),
        tried_at=_parse_dt(row["tried_at"]),
        error=row["error"],
        source_count=int(row["source_count"] or 0),
        lead_source_id=str(row["lead_source_id"] or ""),
        sources=_redaction_sources(row["sources_json"]),
        turn_text=row["turn_text"],
        turn_at=_parse_dt(row["turn_at"]),
    )


def _redaction_sources(raw: str | None) -> tuple[models.RedaccionSource, ...]:
    if not raw:
        return ()
    try:
        items = json.loads(raw)
    except (ValueError, TypeError):
        return ()
    if not isinstance(items, list):
        return ()
    sources: list[models.RedaccionSource] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        source_id = item.get("source_id")
        source_name = item.get("source_name")
        if (
            not isinstance(source_id, str)
            or not isinstance(source_name, str)
            or not source_id
            or not source_name
            or source_id in seen
        ):
            continue
        seen.add(source_id)
        sources.append(
            models.RedaccionSource(
                source_id=source_id, source_name=source_name
            )
        )
    return tuple(sources)


def save_story_redaction(
    conn: sqlite3.Connection,
    story_id: int,
    headline: str,
    standfirst: str,
    paragraphs: Sequence[str],
    model: str,
    prompt_hash: str,
    input_hash: str,
    warnings: Sequence[str],
    now: datetime,
    source_count: int = 0,
    lead_source_id: str = "",
    sources: Sequence[models.RedaccionSource] = (),
) -> None:
    """Guarda una redacción lista y limpia el error anterior."""
    stamp = _iso(now)
    sources_json = json.dumps(
        [
            {"source_id": source.source_id, "source_name": source.source_name}
            for source in sources
        ],
        ensure_ascii=False,
    )
    with conn:
        conn.execute(
            """
            INSERT INTO story_redactions
              (story_id, state, headline, standfirst, paragraphs_json, model,
               prompt_hash, input_hash, warnings_json, created_at, updated_at,
               tried_at, error, source_count, lead_source_id, sources_json)
            VALUES (?, 'lista', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?)
            ON CONFLICT(story_id) DO UPDATE SET
              state = 'lista',
              headline = excluded.headline,
              standfirst = excluded.standfirst,
              paragraphs_json = excluded.paragraphs_json,
              model = excluded.model,
              prompt_hash = excluded.prompt_hash,
              input_hash = excluded.input_hash,
              warnings_json = excluded.warnings_json,
              created_at = COALESCE(story_redactions.created_at, excluded.created_at),
              updated_at = excluded.updated_at,
              tried_at = NULL,
              error = NULL,
              source_count = excluded.source_count,
              lead_source_id = excluded.lead_source_id,
              sources_json = excluded.sources_json,
              headline_vector = NULL
            """,
            (
                story_id,
                headline,
                standfirst,
                json.dumps(list(paragraphs), ensure_ascii=False),
                model,
                prompt_hash,
                input_hash,
                json.dumps(list(warnings), ensure_ascii=False),
                stamp,
                stamp,
                source_count,
                lead_source_id,
                sources_json,
            ),
        )


def redactions_without_vector(
    conn: sqlite3.Connection, limit: int
) -> list[tuple[int, str, str | None]]:
    """Redacciones listas con titular y sin vector, recientes primero."""
    rows = conn.execute(
        """
        SELECT story_id, headline, standfirst FROM story_redactions
        WHERE state = 'lista'
          AND headline IS NOT NULL AND headline <> ''
          AND headline_vector IS NULL
        ORDER BY updated_at DESC, story_id
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [
        (row["story_id"], row["headline"], row["standfirst"]) for row in rows
    ]


def save_headline_vector(
    conn: sqlite3.Connection,
    story_id: int,
    headline: str,
    vector: np.ndarray,
) -> None:
    """Guarda el vector del titular solo si ese titular sigue guardado."""
    with conn:
        conn.execute(
            """
            UPDATE story_redactions SET headline_vector = ?
            WHERE story_id = ? AND headline = ?
            """,
            (models.vec_to_blob(vector), story_id, headline),
        )


def headline_vectors(
    conn: sqlite3.Connection, story_ids: Sequence[int]
) -> dict[int, np.ndarray]:
    """Vectores de los titulares redactados de las historias pedidas."""
    ids = sorted(set(story_ids))
    if not ids:
        return {}
    result: dict[int, np.ndarray] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT story_id, headline_vector FROM story_redactions
            WHERE story_id IN ({placeholders})
              AND headline_vector IS NOT NULL
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            result[row["story_id"]] = models.blob_to_vec(
                row["headline_vector"]
            )
    return result


def article_vectors(
    conn: sqlite3.Connection, article_ids: Sequence[int]
) -> dict[int, np.ndarray]:
    """Embeddings de los artículos pedidos, en una consulta por trozos."""
    ids = sorted(set(article_ids))
    if not ids:
        return {}
    result: dict[int, np.ndarray] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT id, embedding FROM articles
            WHERE id IN ({placeholders}) AND embedding IS NOT NULL
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            result[row["id"]] = models.blob_to_vec(row["embedding"])
    return result


def save_story_turn(
    conn: sqlite3.Connection,
    story_id: int,
    text: str,
    now: datetime,
) -> None:
    """Anota el último giro de una redacción ya guardada."""
    with conn:
        conn.execute(
            "UPDATE story_redactions SET turn_text = ?, turn_at = ? "
            "WHERE story_id = ?",
            (text, _iso(now), story_id),
        )


def update_story_redaction_sources(
    conn: sqlite3.Connection,
    story_id: int,
    sources: Sequence[models.RedaccionSource],
) -> None:
    """Completa las fuentes de una redacción antigua sin tocar su texto."""
    if not sources:
        return
    sources_json = json.dumps(
        [
            {"source_id": source.source_id, "source_name": source.source_name}
            for source in sources
        ],
        ensure_ascii=False,
    )
    with conn:
        conn.execute(
            "UPDATE story_redactions SET sources_json = ? "
            "WHERE story_id = ? AND state = 'lista'",
            (sources_json, story_id),
        )


def mark_story_redaction_failed(
    conn: sqlite3.Connection,
    story_id: int,
    prompt_hash: str,
    input_hash: str,
    error: str,
    warnings: Sequence[str],
    now: datetime,
) -> None:
    """Anota un intento fallido; si había una redacción lista, la conserva."""
    stamp = _iso(now)
    with conn:
        conn.execute(
            """
            INSERT INTO story_redactions
              (story_id, state, prompt_hash, input_hash, warnings_json,
               updated_at, tried_at, error)
            VALUES (?, 'fallida', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(story_id) DO UPDATE SET
              state = CASE
                WHEN story_redactions.state = 'lista' THEN 'lista'
                ELSE 'fallida'
              END,
              prompt_hash = CASE
                WHEN story_redactions.state = 'lista' THEN story_redactions.prompt_hash
                ELSE excluded.prompt_hash
              END,
              input_hash = CASE
                WHEN story_redactions.state = 'lista' THEN story_redactions.input_hash
                ELSE excluded.input_hash
              END,
              warnings_json = excluded.warnings_json,
              updated_at = CASE
                WHEN story_redactions.state = 'lista' THEN story_redactions.updated_at
                ELSE excluded.updated_at
              END,
              tried_at = excluded.tried_at,
              error = excluded.error
            """,
            (
                story_id,
                prompt_hash,
                input_hash,
                json.dumps(list(warnings), ensure_ascii=False),
                stamp,
                stamp,
                error[:500],
            ),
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
            """
            UPDATE stories
            SET first_seen = ?, gen_title = NULL, gen_title_at = NULL,
                gen_title_sources = NULL, gen_title_facts = NULL,
                gen_title_tried_at = NULL, relevance = NULL,
                relevance_at = NULL
            WHERE id = ?
            """,
            (_iso(first_seen), keep_id),
        )
        _recompute_story(conn, keep_id, updated_at)
        conn.execute(
            "DELETE FROM story_redactions WHERE story_id IN (?, ?)",
            (keep_id, drop_id),
        )
        # Los medios que suma la fusión no son una subida de portadas.
        conn.execute(
            "DELETE FROM story_movement WHERE story_id = ?", (keep_id,)
        )
        conn.execute("DELETE FROM stories WHERE id = ?", (drop_id,))
        conn.execute(
            "DELETE FROM story_merge_rejections "
            "WHERE story_a = ? OR story_b = ?",
            (drop_id, drop_id),
        )


def story_vectors(
    conn: sqlite3.Connection, story_ids: Sequence[int]
) -> dict[int, np.ndarray]:
    """Centroides normalizados de las historias pedidas, en una consulta."""
    ids = sorted(set(story_ids))
    if not ids:
        return {}
    result: dict[int, np.ndarray] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT id, centroid FROM stories WHERE id IN ({placeholders})",
            tuple(chunk),
        ).fetchall()
        for row in rows:
            if row["centroid"] is not None:
                result[row["id"]] = models.blob_to_vec(row["centroid"])
    return result


def stories_for_feed(
    conn: sqlite3.Connection,
    since: datetime,
    categories: set[str] | None,
    with_embeddings: bool = True,
) -> list[models.StoryBundle]:
    """Historias recientes, filtradas por categoría.

    Con `with_embeddings=False` los artículos llegan sin vector, que es lo
    más caro de leer; solo lo necesita Opinión.
    """
    conditions = ["updated_at >= ?", "mixed_at IS NULL"]
    params: list[object] = [_iso(since)]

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
    return _build_bundles(conn, rows, with_embeddings)


def story_detail(
    conn: sqlite3.Connection,
    story_id: int,
    with_embeddings: bool = False,
) -> models.StoryBundle:
    """Devuelve una historia con sus artículos y apariencias.

    Por defecto no lee los embeddings: la ficha no los necesita.
    """
    row = conn.execute(
        f"SELECT {_STORY_COLUMNS} FROM stories WHERE id = ?", (story_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Historia {story_id} no existe")
    return _build_bundles(conn, [row], with_embeddings)[0]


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
        LEFT JOIN (
          SELECT id, ts, ok FROM fetches WHERE ts >= ?
        ) f ON f.id = a.fetch_id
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
        (_iso(since), _iso(since), _iso(since)),
    ).fetchall()
    return [(_article(row), row["best_position"]) for row in rows]


def _editorial_row_date(row: sqlite3.Row) -> datetime:
    """Fecha del editorial: la menor de `first_seen` y `published_at`."""
    first = _parse_dt(row["first_seen"])
    published = _parse_dt(row["published_at"])
    if published is None:
        return first
    return min(first, published)


def _dedupe_editorials(rows: Sequence[sqlite3.Row]) -> list[sqlite3.Row]:
    """Quita repetidos del mismo medio y titular a menos de 24 h entre fechas.

    Manda el `id` más bajo de cada grupo de repetidos; los que quedan conservan
    el orden de entrada.
    """
    kept_by_key: dict[tuple[str, str], list[datetime]] = {}
    kept_ids: set[int] = set()
    for row in sorted(rows, key=lambda item: item["id"]):
        key = (row["source_id"], row["title"].strip().casefold())
        current = _editorial_row_date(row)
        earlier = kept_by_key.setdefault(key, [])
        if any(
            abs((current - previous).total_seconds()) < 86400
            for previous in earlier
        ):
            continue
        earlier.append(current)
        kept_ids.add(row["id"])
    return [row for row in rows if row["id"] in kept_ids]


def editorial_articles(
    conn: sqlite3.Connection,
    limit: int,
    offset: int,
    excluded: frozenset[str] = frozenset(),
) -> tuple[list[tuple[models.Article, str]], int]:
    """Editoriales de fuentes activas, recientes primero, con su total.

    Ordena por la fecha del editorial (la menor de `first_seen` y
    `published_at`) y luego por `id`, descendente. Sin leer los vectores;
    `total` es el total tras quitar repetidos y antes de `limit`/`offset`.
    """
    where = ["a.editorial = 1", "s.enabled = 1", "s.removed = 0"]
    params: list[object] = []
    if excluded:
        ids = sorted(excluded)
        placeholders = ", ".join("?" for _ in ids)
        where.append(f"a.source_id NOT IN ({placeholders})")
        params.extend(ids)
    clause = " AND ".join(where)
    rows = conn.execute(
        f"""
        SELECT {_ARTICLE_COLUMNS_LIGHT_ALIASED}, s.name AS source_name
        FROM articles a
        JOIN sources s ON s.id = a.source_id
        WHERE {clause}
        ORDER BY CASE
            WHEN a.published_at IS NULL OR a.first_seen <= a.published_at
            THEN a.first_seen ELSE a.published_at END DESC,
          a.id DESC
        """,
        params,
    ).fetchall()
    kept = _dedupe_editorials(rows)
    total = len(kept)
    if limit <= 0:
        return [], total
    page = kept[offset:offset + limit]
    return [
        (_article(row), row["source_name"])
        for row in page
    ], total


# Palabras vacías habituales que no aportan nada a la búsqueda.
_SEARCH_STOPWORDS = frozenset(
    {
        "que",
        "del",
        "los",
        "las",
        "una",
        "por",
        "con",
        "para",
        "sus",
        "mas",
        "más",
        "como",
        "este",
        "esta",
        "ese",
        "esa",
        "esos",
        "esas",
        "unos",
        "unas",
        "dos",
        "uno",
        "otro",
        "otra",
        "otros",
        "otras",
        "todo",
        "toda",
        "todos",
        "todas",
        "son",
        "fue",
        "han",
        "hay",
        "sin",
        "pero",
        "sino",
        "porque",
        "cuando",
        "donde",
        "desde",
        "hasta",
        "entre",
        "sobre",
    }
)


def search_terms(q: str) -> list[str]:
    """Términos que se buscan: ignora cortos en minúscula y palabras vacías.

    Siglas de 1 o 2 letras en mayúsculas (PP, UE, IA) sí cuentan.
    """
    terms: list[str] = []
    for term in q.split():
        if term.lower() in _SEARCH_STOPWORDS:
            continue
        if len(term) < 3 and not term.isupper():
            continue
        terms.append(term)
    return terms


def search(conn: sqlite3.Connection, q: str, limit: int) -> list[models.Article]:
    """Busca en título y resumen con FTS5, de lo más reciente a lo más antiguo.

    Ignora términos de menos de 3 caracteres en minúscula y palabras vacías;
    no carga los embeddings, que no se usan al mostrar resultados.
    """
    terms = search_terms(q)
    if not terms:
        return []
    escaped = " ".join('"' + term.replace('"', '""') + '"' for term in terms)
    rows = conn.execute(
        f"""
        SELECT {_ARTICLE_COLUMNS_LIGHT_ALIASED}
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


def record_cycle(
    conn: sqlite3.Connection,
    *,
    started: datetime,
    finished: datetime,
    fetched: int,
    failed: int,
    new_articles: int,
    tagged: int,
    tag_failed: int,
    new_stories: int,
    joined: int,
    asked_ai: int,
    digest: bool,
    purged: int,
    errors: Sequence[str],
) -> int:
    """Guarda un ciclo con actividad en el historial del monitor."""
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO cycles
              (started, finished, fetched, failed, new_articles, tagged,
               tag_failed, new_stories, joined, asked_ai, view_matches,
               digest, purged, errors)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                _iso(started),
                _iso(finished),
                fetched,
                failed,
                new_articles,
                tagged,
                tag_failed,
                new_stories,
                joined,
                asked_ai,
                1 if digest else 0,
                purged,
                json.dumps(list(errors), ensure_ascii=False),
            ),
        )
    return cursor.lastrowid


def purge(
    conn: sqlite3.Connection,
    before: datetime,
    cycles_before: datetime | None = None,
) -> int:
    """Vacía el vector de los artículos antiguos y devuelve cuántos vació.

    Los artículos, historias, apariencias y recogidas se conservan: la
    hemeroteca es también el archivo de portadas. El vector solo se usa para
    agrupar (ventana de horas), así que a partir de ahí se tira para ahorrar
    sus ~16 KB por artículo. El consumo de IA de más de 400 días sí se borra.
    Con `cycles_before` se borran también los ciclos del monitor anteriores a
    esa fecha.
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
        if cycles_before is not None:
            conn.execute(
                "DELETE FROM cycles WHERE started < ?",
                (_iso(cycles_before),),
            )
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
        wp_json_urls=(
            tuple(json.loads(row["wp_json_urls"]))
            if "wp_json_urls" in row.keys()
            else ()
        ),
        scrape_home=bool(row["scrape_home"]),
        selector=row["selector"],
        enabled=bool(row["enabled"]),
        cadence_min=row["cadence_min"],
        origin=row["origin"],
        removed=bool(row["removed"]),
        proxy_mode=row["proxy_mode"],
        ideology=row["ideology"],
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
        image_credit=row["image_credit"],
    )


def _build_bundles(
    conn: sqlite3.Connection,
    stories: Sequence[sqlite3.Row],
    with_embeddings: bool = True,
) -> list[models.StoryBundle]:
    """Monta varias historias con un número fijo de consultas."""
    if not stories:
        return []

    story_ids = [story["id"] for story in stories]
    articles_by_story: dict[int, list[models.Article]] = {
        story_id: [] for story_id in story_ids
    }
    columns = _ARTICLE_COLUMNS if with_embeddings else _ARTICLE_COLUMNS_LIGHT
    for chunk in _chunks(story_ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT {columns} FROM articles
            WHERE story_id IN ({placeholders})
            ORDER BY story_id, first_seen, id
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            articles_by_story[row["story_id"]].append(_article(row))

    articles = [
        article
        for story_id in story_ids
        for article in articles_by_story[story_id]
    ]
    latest_ok = _latest_ok_fetch_ids(
        conn, {article.source_id for article in articles}
    )
    appearance_rows = _appearance_rows(
        conn,
        {article.id: latest_ok.get(article.source_id) for article in articles},
    )
    names = _source_names(conn, {article.source_id for article in articles})
    article_by_id = {article.id: article for article in articles}
    appearances = {
        article_id: models.Appearance(
            article_id=article_id,
            source_id=article_by_id[article_id].source_id,
            position=position,
            heading_level=heading_level,
        )
        for article_id, (position, heading_level) in appearance_rows.items()
    }

    bundles: list[models.StoryBundle] = []
    for story in stories:
        story_articles = sorted(
            articles_by_story[story["id"]],
            key=lambda article: _feed_sort_key(article, appearances),
        )
        source_names = {
            source_id: names[source_id]
            for source_id in {article.source_id for article in story_articles}
            if source_id in names
        }
        bundles.append(
            models.StoryBundle(
                id=story["id"],
                title=story_articles[0].title
                if story_articles
                else story["title"],
                first_seen=_parse_dt(story["first_seen"]),
                updated_at=_parse_dt(story["updated_at"]),
                articles=tuple(story_articles),
                appearances=tuple(
                    appearances[article.id]
                    for article in story_articles
                    if article.id in appearances
                ),
                source_names=source_names,
                generated_title=story["gen_title"],
                generated_at=_parse_dt(story["gen_title_at"]),
                relevance=story["relevance"],
                relevance_at=_parse_dt(story["relevance_at"]),
            )
        )
    return bundles


def _appearance_rows(
    conn: sqlite3.Connection, expected_fetch: dict[int, int | None]
) -> dict[int, tuple[int | None, int | None]]:
    """Posición y nivel de cada artículo en el último fetch correcto de su medio."""
    wanted = {
        article_id: fetch_id
        for article_id, fetch_id in expected_fetch.items()
        if fetch_id is not None
    }
    if not wanted:
        return {}

    fetch_ids = list({fetch_id for fetch_id in wanted.values()})
    result: dict[int, tuple[int | None, int | None]] = {}
    # Dos listas IN en la misma consulta: cada una, como mucho, medio tramo.
    half = _BATCH_SIZE // 2
    for article_chunk in _chunks(list(wanted), half):
        article_placeholders = ", ".join("?" for _ in article_chunk)
        for fetch_chunk in _chunks(fetch_ids, half):
            fetch_placeholders = ", ".join("?" for _ in fetch_chunk)
            rows = conn.execute(
                f"""
                SELECT fetch_id, article_id, position, heading_level
                FROM appearances
                WHERE article_id IN ({article_placeholders})
                  AND fetch_id IN ({fetch_placeholders})
                """,
                tuple(article_chunk) + tuple(fetch_chunk),
            ).fetchall()
            for row in rows:
                if wanted[row["article_id"]] != row["fetch_id"]:
                    continue
                result[row["article_id"]] = (
                    row["position"],
                    row["heading_level"],
                )
    return result


def _latest_ok_fetch_ids(
    conn: sqlite3.Connection, source_ids: set[str]
) -> dict[str, int]:
    """Último fetch correcto de cada medio, con una consulta por tramo."""
    result: dict[str, int] = {}
    for chunk in _chunks(sorted(source_ids)):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT f.source_id, f.id
            FROM fetches f
            WHERE f.source_id IN ({placeholders})
              AND f.id = (
                SELECT f2.id FROM fetches f2
                WHERE f2.source_id = f.source_id AND f2.ok = 1
                ORDER BY f2.ts DESC, f2.id DESC LIMIT 1
              )
            """,
            tuple(chunk),
        ).fetchall()
        result.update({row["source_id"]: row["id"] for row in rows})
    return result


def unplaced_sources(conn: sqlite3.Connection) -> frozenset[str]:
    """Medios activos sin ningún puesto en su última recogida correcta.

    Son los que se leen solo por RSS: tienen artículos, pero no portada.
    """
    latest = _latest_ok_fetch_ids(
        conn,
        {
            row["id"]
            for row in conn.execute(
                "SELECT id FROM sources WHERE enabled = 1 AND removed = 0"
            )
        },
    )
    return frozenset(
        source_id
        for source_id, fetch_id in latest.items()
        if conn.execute(
            "SELECT 1 FROM appearances "
            "WHERE fetch_id = ? AND position IS NOT NULL LIMIT 1",
            (fetch_id,),
        ).fetchone()
        is None
    )


def _source_names(
    conn: sqlite3.Connection, source_ids: set[str]
) -> dict[str, str]:
    """Nombres de los medios pedidos, con una consulta por tramo."""
    result: dict[str, str] = {}
    for chunk in _chunks(sorted(source_ids)):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT id, name FROM sources WHERE id IN ({placeholders})",
            tuple(chunk),
        ).fetchall()
        result.update({row["id"]: row["name"] for row in rows})
    return result


def _chunks(values: Sequence, size: int = _BATCH_SIZE) -> list[list]:
    """Trocea una secuencia para no pasar el tope de variables de SQLite."""
    return [
        list(values[index : index + size])
        for index in range(0, len(values), size)
    ]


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
