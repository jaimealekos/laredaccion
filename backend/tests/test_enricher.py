"""Pruebas del módulo de etiquetado en lote, sin red."""

import re
from datetime import datetime, timezone

import numpy as np
import pytest

from laredaccion import models, storage
from laredaccion.ai_client import AIError
from laredaccion.enricher import (
    build_tag_prompt,
    embedding_text,
    enrich_pending,
    parse_tag_response,
)

UTC = timezone.utc
_DIMS = 1024


def _article(article_id=1, title="Titular", summary=None):
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    return models.Article(
        id=article_id,
        source_id="uno",
        url=f"https://uno.example/{article_id}",
        title=title,
        summary=summary,
        section=None,
        image=None,
        published_at=None,
        first_seen=now,
        last_seen=now,
        topic=None,
        subtopic=None,
        entities=(),
        kind=None,
        scope=None,
        embedding=None,
        story_id=None,
    )


def _source():
    return models.SourceDef(
        id="uno",
        name="Uno",
        category="general",
        home_url="https://uno.example",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )


def _item(url, title, position=None):
    return models.RawItem(
        source_id="uno",
        url=url,
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=position,
        heading_level=None,
    )


def _db_with_articles(tmp_path, count, titles=None):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    names = titles or [f"Titular {index}" for index in range(count)]
    items = tuple(
        _item(
            url=f"https://uno.example/{index}",
            title=names[index],
            position=index,
        )
        for index in range(count)
    )
    ids = storage.record_fetch(
        conn,
        "uno",
        models.FetchOutcome(ok=True, error=None, items=items),
        now,
    )
    return conn, ids


def _prompt_entries(user):
    """Devuelve (índice, fuente, título) de cada titular del prompt."""
    entries = []
    for match in re.finditer(
        r"(?m)^(\d+)\. \[([^\]]+)\] (.+)$", user
    ):
        rest = match.group(3)
        title = rest.split(" — ", 1)[0]
        entries.append((int(match.group(1)), match.group(2), title))
    return entries


def _valid_item(index):
    return {
        "i": index,
        "topic": "sociedad",
        "subtopic": "breve",
        "entities": ["Uno", "Dos"],
        "kind": "noticia",
        "scope": "espana",
    }


class FakeAI:
    """IA simulada: responde a cada lote sin red."""

    def __init__(self, omit_title=None, fail_chat=False, fail_embed=False):
        self.omit_title = omit_title
        self.fail_chat = fail_chat
        self.fail_embed = fail_embed
        self.chat_calls = []
        self.embed_calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.chat_calls.append(
            {"kind": kind, "system": system, "user": user}
        )
        if self.fail_chat:
            raise AIError("IA caída")
        items = [
            _valid_item(index)
            for index, _, title in _prompt_entries(user)
            if title != self.omit_title
        ]
        return {"items": items}

    def embed(self, kind, texts):
        self.embed_calls.append(list(texts))
        if self.fail_embed:
            raise AIError("IA caída")
        return np.full((len(texts), _DIMS), 0.5, dtype=np.float32)


def test_build_tag_prompt_numera_titulares_y_lista_categorias():
    articles = [
        _article(1, "Primero"),
        _article(2, "Segundo", summary="Resumen breve"),
        _article(3, "Tercero"),
    ]

    system, user = build_tag_prompt(articles)

    assert "clasificador" in system.lower()
    assert "0. [uno] Primero" in user
    assert "1. [uno] Segundo — Resumen breve" in user
    assert "2. [uno] Tercero" in user
    assert all(topic in user for topic in models.TOPICS)
    assert all(kind in user for kind in models.KINDS)
    assert all(scope in user for scope in models.SCOPES)


def test_parse_tag_response_normaliza_claves_y_descarta_invalidos():
    articles = [_article(1), _article(2)]
    data = {
        "items": [
            {
                "i": 0,
                "topic": "inventado",
                "subtopic": "  ",
                "entities": [
                    "Uno",
                    "uno",
                    "Dos",
                    "Dos",
                    "Tres",
                    "Cuatro",
                    "Cinco",
                    "Seis",
                    "Siete",
                    "Ocho",
                    "Nueve",
                ],
                "kind": "noticia",
                "scope": "espana",
            },
            {"i": 99, "topic": "economia"},
            {
                "i": 1,
                "topic": "economia",
                "subtopic": "Bolsa",
                "entities": [],
                "kind": "inventado",
                "scope": "luna",
            },
            {
                "i": 0,
                "topic": "economia",
                "kind": "noticia",
                "scope": "espana",
            },
        ]
    }

    parsed = parse_tag_response(data, articles)

    assert set(parsed) == {1, 2}
    assert parsed[1]["topic"] == "otros"
    assert parsed[1]["subtopic"] is None
    assert parsed[1]["entities"] == (
        "Uno",
        "Dos",
        "Tres",
        "Cuatro",
        "Cinco",
        "Seis",
    )
    assert parsed[2]["topic"] == "economia"
    assert parsed[2]["kind"] == "otros"
    assert parsed[2]["scope"] == "espana"
    assert parse_tag_response({"otra": []}, articles) == {}
    assert parse_tag_response({"items": "no es lista"}, articles) == {}


def test_embedding_text_usa_titulo_y_resumen_recortado():
    article = _article(1, "Titular", summary="x" * 400)
    prefix = models.ARTICLE_EMBED_INSTRUCTION
    assert embedding_text(article) == prefix + "Titular. " + "x" * 300
    assert embedding_text(_article(2, "Solo título")) == prefix + "Solo título"


def test_enrich_pending_procesa_lotes_y_guarda_embeddings(tmp_path):
    conn, _ = _db_with_articles(tmp_path, 5)
    try:
        ai = FakeAI()

        stats = enrich_pending(conn, ai, batch_size=2, max_attempts=3)

        assert stats == models.EnrichStats(tagged=5, failed=0)
        assert len(ai.chat_calls) == 3
        assert [len(call) for call in ai.embed_calls] == [2, 2, 1]
        rows = conn.execute(
            "SELECT tagged, embedding FROM articles ORDER BY id"
        ).fetchall()
        assert all(row["tagged"] == 1 for row in rows)
        for row in rows:
            assert models.blob_to_vec(row["embedding"]).shape == (_DIMS,)
        assert storage.pending_enrichment(conn, 10, 3) == []
    finally:
        conn.close()


def test_enrich_pending_articulo_omitido_suma_intento_y_sigue_pendiente(
    tmp_path,
):
    conn, ids = _db_with_articles(
        tmp_path, 2, titles=["Titular 0", "Titular 1"]
    )
    try:
        ai = FakeAI(omit_title="Titular 1")

        stats = enrich_pending(conn, ai, batch_size=2, max_attempts=100)

        assert stats.tagged == 1
        pending = storage.pending_enrichment(conn, 10, 100)
        assert [article.id for article in pending] == [ids[1]]
        assert pending[0].topic is None
        row = conn.execute(
            "SELECT tagged, tag_attempts FROM articles WHERE id = ?",
            (ids[1],),
        ).fetchone()
        assert row["tagged"] == 0
        assert row["tag_attempts"] >= 1
        other = conn.execute(
            "SELECT tagged, topic FROM articles WHERE id = ?", (ids[0],)
        ).fetchone()
        assert other["tagged"] == 1
        assert other["topic"] == "sociedad"
    finally:
        conn.close()


@pytest.mark.parametrize("failure", ["chat", "embed"])
def test_enrich_pending_ai_error_marca_lote_y_para(tmp_path, failure):
    conn, _ = _db_with_articles(tmp_path, 5)
    try:
        ai = FakeAI(
            fail_chat=failure == "chat", fail_embed=failure == "embed"
        )

        stats = enrich_pending(conn, ai, batch_size=2, max_attempts=3)

        assert stats == models.EnrichStats(tagged=0, failed=2)
        assert len(ai.chat_calls) == 1
        assert len(ai.embed_calls) == (0 if failure == "chat" else 1)
        attempts = [
            row["tag_attempts"]
            for row in conn.execute(
                "SELECT tag_attempts FROM articles ORDER BY id"
            )
        ]
        assert attempts == [1, 1, 0, 0, 0]
    finally:
        conn.close()


def test_enrich_pending_como_maximo_veinte_lotes_por_llamada(tmp_path):
    conn, _ = _db_with_articles(tmp_path, 25)
    try:
        ai = FakeAI()

        stats = enrich_pending(conn, ai, batch_size=1, max_attempts=3)

        assert stats == models.EnrichStats(tagged=20, failed=0)
        assert len(ai.chat_calls) == 20
        assert len(storage.pending_enrichment(conn, 100, 3)) == 5
    finally:
        conn.close()


def test_articulo_deja_de_ser_pendiente_tras_max_attempts(tmp_path):
    conn, ids = _db_with_articles(tmp_path, 1, titles=["Solo"])
    try:
        ai = FakeAI(omit_title="Solo")

        stats = enrich_pending(conn, ai, batch_size=5, max_attempts=2)

        assert stats == models.EnrichStats(tagged=0, failed=2)
        row = conn.execute(
            "SELECT tagged, tag_attempts FROM articles WHERE id = ?",
            (ids[0],),
        ).fetchone()
        assert row["tagged"] == 0
        assert row["tag_attempts"] == 2
        assert storage.pending_enrichment(conn, 10, 2) == []
    finally:
        conn.close()
