"""Pruebas del módulo de vistas personalizadas, sin red."""

from datetime import datetime, timezone

import numpy as np
import pytest

from laredaccion import accounts, models, storage, userdata
from laredaccion.ai_client import AIError
from laredaccion.config import ViewParams
from laredaccion.views import (
    build_match_prompt,
    create_view,
    match_new,
    match_view,
    parse_match_response,
)

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
PARAMS = ViewParams()


def _unit(x, y):
    array = np.asarray([x, y], dtype=np.float32)
    return array / np.linalg.norm(array)


def _article(article_id=1, title="Titular", summary=None):
    return models.Article(
        id=article_id,
        source_id="uno",
        url=f"https://uno.example/{article_id}",
        title=title,
        summary=summary,
        section=None,
        image=None,
        published_at=None,
        first_seen=NOW,
        last_seen=NOW,
        topic="sociedad",
        subtopic=None,
        entities=(),
        kind="noticia",
        scope="espana",
        embedding=_unit(1.0, 0.0),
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


def _insert(conn, entries, now=NOW):
    """Guarda artículos etiquetados a partir de (slug, coseno, título)."""
    items = tuple(
        models.RawItem(
            source_id="uno",
            url=f"https://uno.example/{slug}",
            title=title,
            summary=None,
            section=None,
            image=None,
            published_at=None,
            position=None,
            heading_level=None,
        )
        for slug, _cos, title in entries
    )
    article_ids = storage.record_fetch(
        conn,
        "uno",
        models.FetchOutcome(ok=True, error=None, items=items),
        now,
    )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article_id,
                topic="sociedad",
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=_unit(cos, np.sqrt(max(0.0, 1.0 - cos**2))),
            )
            for article_id, (_slug, cos, _title) in zip(article_ids, entries)
        ],
    )
    return storage.articles_by_ids(conn, article_ids)


def _user(conn):
    existing = accounts.list_users(conn)
    if existing:
        return existing[0].id
    return accounts.create_user(conn, "tester", "tester@example.com").id


def _view(conn, name="China", description="Titulares sobre China", embedding=None):
    vector = embedding if embedding is not None else _unit(1.0, 0.0)
    return userdata.create_view(
        conn, _user(conn), name, description, vector
    )


class FakeAI:
    """IA falsa: respuestas preparadas y llamadas registradas, sin red."""

    def __init__(self, responses=(), embed_vector=None, embed_error=False):
        self._responses = list(responses)
        self._embed_vector = embed_vector
        self._embed_error = embed_error
        self.chat_calls = []
        self.embed_calls = []
        self.embed_kinds = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.chat_calls.append(
            {"kind": kind, "system": system, "user": user, "max_tokens": max_tokens}
        )
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def embed(self, kind, texts):
        self.embed_kinds.append(kind)
        self.embed_calls.append(list(texts))
        if self._embed_error:
            raise AIError("caída simulada")
        vector = (
            self._embed_vector
            if self._embed_vector is not None
            else _unit(1.0, 0.0)
        )
        return np.stack(
            [np.asarray(vector, dtype=np.float32) for _ in texts]
        )


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    storage.sync_sources(connection, [_source()])
    yield connection
    connection.close()


def test_build_match_prompt_incluye_seccion_titulares_y_esquema():
    view = models.View(
        id=1,
        name="China en España",
        description="Titulares sobre China",
        embedding=_unit(1.0, 0.0),
        created_at=NOW,
    )
    articles = [
        _article(1, "Primero", "Resumen primero"),
        _article(2, "Segundo"),
    ]

    system, user = build_match_prompt(view, articles)

    assert "cumple todas sus condiciones" in system
    assert "lo mencione de pasada" in system
    assert '"match"' not in system
    assert "Sección: China en España — Titulares sobre China" in user
    assert "0. Primero — Resumen primero" in user
    assert "1. Segundo" in user
    assert '"match"' in user


def test_parse_match_response_convierte_indices_y_descarta_invalidos():
    assert parse_match_response({"match": [0, 2]}, 3) == [True, False, True]
    assert parse_match_response({"match": []}, 2) == [False, False]
    assert parse_match_response({"match": [5, -1, "1", 1.0, True]}, 2) == [
        False,
        False,
    ]
    assert parse_match_response({}, 2) == [False, False]
    assert parse_match_response({"match": None}, 2) == [False, False]
    assert parse_match_response([0], 2) == [False, False]


def test_coseno_alto_y_bajo_se_deciden_sin_consultar_la_ia(conn):
    articles = _insert(
        conn, [("alta", 0.9, "Alta"), ("baja", 0.1, "Baja")]
    )
    view = _view(conn)
    fake = FakeAI()

    matched = match_view(conn, fake, view, PARAMS, NOW)

    assert matched == 1
    assert fake.chat_calls == []
    stored = {
        row["article_id"]: bool(row["match"])
        for row in conn.execute(
            "SELECT article_id, match FROM view_matches"
        )
    }
    assert stored == {articles[0].id: True, articles[1].id: False}


def test_coseno_dudoso_confirmado_por_la_ia_guarda_su_historia(conn):
    articles = _insert(conn, [("duda", 0.6, "Titular dudoso")])
    story_id = storage.create_story(conn, articles[0])
    view = _view(conn)
    fake = FakeAI([{"match": [0]}])

    matched = match_view(conn, fake, view, PARAMS, NOW)

    assert matched == 1
    assert len(fake.chat_calls) == 1
    assert fake.chat_calls[0]["kind"] == "view_match"
    assert userdata.view_story_ids(conn, view.id) == {story_id}


def test_segundo_match_view_no_vuelve_a_preguntar_por_decididos(conn):
    _insert(conn, [("duda", 0.6, "Titular dudoso")])
    view = _view(conn)
    fake = FakeAI([{"match": [0]}])

    assert match_view(conn, fake, view, PARAMS, NOW) == 1
    assert match_view(conn, fake, view, PARAMS, NOW) == 0
    assert len(fake.chat_calls) == 1


def test_ai_error_no_guarda_dudosos_y_el_siguiente_ciclo_los_decide(conn):
    _insert(conn, [("duda", 0.6, "Titular dudoso")])
    view = _view(conn)
    failing = FakeAI([AIError("caída simulada")])

    assert match_view(conn, failing, view, PARAMS, NOW) == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM view_matches"
    ).fetchone()[0] == 0

    working = FakeAI([{"match": [0]}])
    assert match_view(conn, working, view, PARAMS, NOW) == 1


def test_ai_error_en_un_lote_no_guarda_ese_ni_los_siguientes(conn):
    _insert(
        conn,
        [
            ("duda0", 0.6, "Duda 0"),
            ("duda1", 0.6, "Duda 1"),
            ("duda2", 0.6, "Duda 2"),
        ],
    )
    view = _view(conn)
    fake = FakeAI([{"match": [0]}, AIError("caída simulada")])
    params = ViewParams(batch_size=1)

    matched = match_view(conn, fake, view, params, NOW)

    assert matched == 1
    assert len(fake.chat_calls) == 2
    assert conn.execute(
        "SELECT COUNT(*) FROM view_matches"
    ).fetchone()[0] == 1


def test_los_dudosos_se_preguntan_en_lotes_de_batch_size(conn):
    _insert(
        conn,
        [
            ("duda0", 0.6, "Duda 0"),
            ("duda1", 0.6, "Duda 1"),
            ("duda2", 0.6, "Duda 2"),
        ],
    )
    view = _view(conn)
    fake = FakeAI([{"match": [0]}, {"match": [0]}])
    params = ViewParams(batch_size=2)

    matched = match_view(conn, fake, view, params, NOW)

    assert matched == 2
    assert len(fake.chat_calls) == 2
    assert "0. Duda 0" in fake.chat_calls[0]["user"]
    assert "1. Duda 1" in fake.chat_calls[0]["user"]
    assert "0. Duda 2" in fake.chat_calls[1]["user"]


def test_create_view_usa_el_nombre_si_la_descripcion_esta_vacia(conn):
    fake = FakeAI()

    view = create_view(conn, fake, _user(conn), "China", "   ", PARAMS, NOW)

    assert view.description == "China"
    saved = userdata.list_views(conn, _user(conn))
    assert len(saved) == 1
    assert saved[0].name == "China"
    assert saved[0].description == "China"
    assert fake.embed_calls == [[models.QUERY_EMBED_INSTRUCTION + "China. China"]]
    assert fake.embed_kinds == ["view_embed"]


def test_create_view_nombre_repetido_lanza_value_error(conn):
    fake = FakeAI()
    create_view(conn, fake, _user(conn), "China", "", PARAMS, NOW)

    with pytest.raises(ValueError):
        create_view(conn, fake, _user(conn), "china", "Otra", PARAMS, NOW)

    assert len(userdata.list_views(conn, _user(conn))) == 1


def test_create_view_con_embedding_fallido_lanza_ai_error_y_no_crea(conn):
    fake = FakeAI(embed_error=True)

    with pytest.raises(AIError):
        create_view(conn, fake, _user(conn), "China", "", PARAMS, NOW)

    assert userdata.list_views(conn, _user(conn)) == []


def test_create_view_empareja_los_articulos_desde_since(conn):
    articles = _insert(conn, [("alta", 0.9, "Alta")])
    fake = FakeAI()

    view = create_view(conn, fake, _user(conn), "China", "Titulares sobre China", PARAMS, NOW)

    assert fake.embed_calls == [[models.QUERY_EMBED_INSTRUCTION + "China. Titulares sobre China"]]
    stored = conn.execute(
        "SELECT article_id, match FROM view_matches WHERE view_id = ?",
        (view.id,),
    ).fetchall()
    assert [(row["article_id"], bool(row["match"])) for row in stored] == [
        (articles[0].id, True)
    ]


def test_match_new_suma_los_encajes_de_todas_las_vistas(conn):
    _insert(conn, [("alta", 0.9, "Alta"), ("baja", 0.1, "Baja")])
    _view(conn, name="Alta", embedding=_unit(1.0, 0.0))
    _view(conn, name="Baja", embedding=_unit(0.0, 1.0))
    fake = FakeAI()

    matched = match_new(conn, fake, PARAMS, NOW)

    assert matched == 2
    assert fake.chat_calls == []


def test_match_view_sin_articulos_devuelve_cero(conn):
    view = _view(conn)
    fake = FakeAI()

    assert match_view(conn, fake, view, PARAMS, NOW) == 0
    assert fake.chat_calls == []
