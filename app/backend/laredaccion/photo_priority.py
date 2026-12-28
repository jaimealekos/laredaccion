"""Prioridad de las fotos de una historia.

Lista única ordenada de medios y etiquetas. Los medios que no están en la
lista quedan detrás, en el orden automático. La prioridad solo afecta a las
fotos: no cambia qué titular encabeza la historia ni el orden de los medios.
"""

import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone

from . import models

DEFAULT_TAGS = ("Associated Press", "AP", "Reuters", "AFP")
MAX_TAGS = 50
TAG_MIN = 2
TAG_MAX = 60
FEED_MAX_PHOTOS = 6
_TAG_BOUNDARY = r"(?<![a-z0-9])"
_TAG_END_BOUNDARY = r"(?![a-z0-9])"


class PhotoPriorityError(ValueError):
    """Entrada de prioridad de fotos inválida, con mensaje para el administrador."""


def default_entries() -> list[dict]:
    """Lista por defecto cuando aún no hay nada guardado."""
    return [{"type": "tag", "text": text} for text in DEFAULT_TAGS]


def get_entries(conn: sqlite3.Connection) -> list[dict]:
    """Lista guardada; sin fila, las etiquetas por defecto.

    Al leer se descartan los medios que se hayan quitado después.
    """
    row = conn.execute(
        "SELECT entries FROM photo_priority WHERE id = 1"
    ).fetchone()
    if row is None:
        return default_entries()
    try:
        raw = json.loads(row["entries"])
    except (TypeError, ValueError):
        raise PhotoPriorityError(
            "La prioridad de fotos guardada no es un JSON válido"
        ) from None
    if not isinstance(raw, list):
        raise PhotoPriorityError(
            "La prioridad de fotos guardada tiene que ser una lista"
        )
    active = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM sources WHERE removed = 0"
        ).fetchall()
    }
    entries: list[dict] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        kind = item.get("type")
        if kind == "source":
            source_id = item.get("id")
            if isinstance(source_id, str) and source_id in active:
                entries.append({"type": "source", "id": source_id})
        elif kind == "tag":
            text = item.get("text")
            if isinstance(text, str):
                entries.append({"type": "tag", "text": text})
    return entries


def save_entries(
    conn: sqlite3.Connection,
    entries: Sequence[object],
    now: datetime,
) -> list[dict]:
    """Valida, limpia y guarda la lista; lanza `PhotoPriorityError` si no vale."""
    cleaned = _clean_entries(conn, entries)
    with conn:
        conn.execute(
            """
            INSERT INTO photo_priority (id, entries, updated_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              entries = excluded.entries,
              updated_at = excluded.updated_at
            """,
            (json.dumps(cleaned, ensure_ascii=False), _iso(now)),
        )
    return cleaned


def order_photos(
    photos: Sequence[Mapping[str, object]],
    entries: Sequence[Mapping[str, object]],
) -> list[dict]:
    """Ordena las fotos según la lista y quita las direcciones repetidas.

    Cada foto de entrada es un artículo con `url`, `credit`, `source_id` y
    `source_name`. Una dirección repetida cuenta como una foto: queda en el
    puesto mejor de sus artículos y toma autor y medio del primer artículo con
    autor o, si ninguno lo tiene, del primero.
    """
    groups: dict[str, list[Mapping[str, object]]] = {}
    order: list[str] = []
    for photo in photos:
        url = photo.get("url")
        if not isinstance(url, str) or not url:
            continue
        if url not in groups:
            groups[url] = []
            order.append(url)
        groups[url].append(photo)

    tag_patterns: list[tuple[int, re.Pattern[str]]] = []
    source_positions: dict[str, int] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            continue
        kind = entry.get("type")
        if kind == "source":
            source_id = entry.get("id")
            if isinstance(source_id, str) and source_id not in source_positions:
                source_positions[source_id] = index
        elif kind == "tag":
            text = entry.get("text")
            if isinstance(text, str):
                plain = _plain(text)
                if plain.strip():
                    pattern = re.compile(
                        _TAG_BOUNDARY + re.escape(plain) + _TAG_END_BOUNDARY
                    )
                    tag_patterns.append((index, pattern))

    ranked: list[tuple[int, int, dict]] = []
    for original_index, url in enumerate(order):
        group = groups[url]
        best: int | None = None
        for photo in group:
            source_id = photo.get("source_id")
            if isinstance(source_id, str) and source_id in source_positions:
                position = source_positions[source_id]
                if best is None or position < best:
                    best = position
            credit = photo.get("credit")
            if isinstance(credit, str) and credit.strip():
                plain_credit = _plain(credit)
                for position, pattern in tag_patterns:
                    if pattern.search(plain_credit):
                        if best is None or position < best:
                            best = position
        representative = next(
            (
                photo
                for photo in group
                if isinstance(photo.get("credit"), str)
                and str(photo.get("credit")).strip()
            ),
            group[0],
        )
        credit = representative.get("credit")
        source_id = representative.get("source_id")
        source_name = representative.get("source_name")
        output = {
            "url": url,
            "credit": credit if isinstance(credit, str) else None,
            "source_id": source_id,
            "source_name": source_name,
        }
        ranked.append(
            (best if best is not None else len(entries), original_index, output)
        )
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in ranked]


def _clean_entries(
    conn: sqlite3.Connection, entries: Sequence[object]
) -> list[dict]:
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise PhotoPriorityError("Las entradas tienen que ser una lista")
    active = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM sources WHERE removed = 0"
        ).fetchall()
    }
    cleaned: list[dict] = []
    seen_sources: set[str] = set()
    seen_tags: set[str] = set()
    for item in entries:
        if not isinstance(item, Mapping):
            raise PhotoPriorityError("Cada entrada tiene que ser un objeto")
        kind = item.get("type")
        if kind == "source":
            raw_id = item.get("id")
            source_id = raw_id.strip() if isinstance(raw_id, str) else ""
            if not source_id:
                raise PhotoPriorityError(
                    "Cada medio de la prioridad necesita su identificador"
                )
            if source_id not in active:
                raise PhotoPriorityError(
                    f"El medio '{source_id}' no existe"
                )
            if source_id in seen_sources:
                continue
            seen_sources.add(source_id)
            cleaned.append({"type": "source", "id": source_id})
        elif kind == "tag":
            raw_text = item.get("text")
            if not isinstance(raw_text, str):
                raise PhotoPriorityError(
                    "Cada etiqueta necesita un texto"
                )
            text = " ".join(raw_text.split())
            if len(text) < TAG_MIN:
                raise PhotoPriorityError(
                    "La etiqueta debe tener al menos 2 caracteres"
                )
            if len(text) > TAG_MAX:
                raise PhotoPriorityError(
                    "La etiqueta no puede pasar de 60 caracteres"
                )
            if not any(character.isalnum() for character in text):
                raise PhotoPriorityError(
                    "La etiqueta debe tener alguna letra o número"
                )
            key = _plain(text)
            if key in seen_tags:
                continue
            seen_tags.add(key)
            cleaned.append({"type": "tag", "text": text})
        else:
            raise PhotoPriorityError(
                f"Tipo de entrada desconocido: {kind!r}"
            )
    if len(seen_tags) > MAX_TAGS:
        raise PhotoPriorityError("No se pueden añadir más de 50 etiquetas")
    return cleaned


def _plain(value: str) -> str:
    """Minúsculas, sin tildes y con los espacios normalizados."""
    folded = models.sort_key(value)
    return " ".join(folded.split())


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()
