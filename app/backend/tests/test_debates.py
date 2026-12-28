"""Pruebas de debates de opinión, sin red y con IA simulada."""

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import (
    accounts,
    config,
    debates,
    models,
    opinion,
    opinion_kinds,
    storage,
)
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings
from laredaccion.pipeline import CycleReport, Pipeline

UTC = timezone.utc
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
_LINE_RE = re.compile(r"(?m)^(\d+)\. \[")
GROUP = debates.GROUP_PROMPT
STANCE = debates.STANCE_PROMPT
VERIFY = debates.VERIFY_PROMPT


QUESTION = "¿Apoyas la medida?"


def _agree(user, read):
    """Lectura de comprobación que ve lo que dicen los titulares de prueba."""
    answers = []
    for line in user.splitlines():
        match = _LINE_RE.match(line)
        if match:
            stance = "unclear"
            if "A favor de la medida" in line:
                stance = "yes"
            elif "En contra de la medida" in line:
                stance = "no"
            answers.append({"n": int(match.group(1)), "stance": stance})
    return {"answers": answers}


class FakeAI:
    """`calls` son agrupado y posturas; las comprobaciones van en `checks`."""

    def __init__(self, handler, verifier=_agree):
        self.handler = handler
        self.verifier = verifier
        self.calls = []
        self.checks = []
        self.ready = True
        self.problem = None

    def chat_json(self, kind, system, user, max_tokens=8000):
        if system == VERIFY:
            self.checks.append(user)
            return self.verifier(user, len(self.checks))
        self.calls.append({"kind": kind, "system": system, "user": user})
        return self.handler(kind, system, user, len(self.calls))


def _source_def(source_id, name=None):
    return models.SourceDef(
        id=source_id,
        name=name or source_id.upper(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _seed(
    conn,
    source_id,
    key,
    *,
    now=NOW,
    seen=None,
    title=None,
    summary=None,
    author=None,
    position=None,
    url=None,
    kind="opinion",
    image=None,
):
    item = models.RawItem(
        source_id=source_id,
        url=url or f"https://{source_id}.example/opinion/{key}",
        title=title or f"Titular {key}",
        summary=summary,
        section=None,
        image=image,
        published_at=None,
        position=position,
        heading_level=None,
        author=author,
    )
    ids = storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(ok=True, error=None, items=(item,)),
        seen or now,
    )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=ids[0],
                topic="opinion",
                subtopic=None,
                entities=(),
                kind=kind,
                scope="espana",
                embedding=np.array([1.0, 0.0], dtype=np.float32),
            )
        ],
    )
    return storage.articles_by_ids(conn, [ids[0]])[0]


def _names(conn):
    return {
        source.id: source.name
        for source in storage.list_sources(conn, include_removed=True)
    }


def _indices(user):
    return [int(match.group(1)) for match in _LINE_RE.finditer(user)]


def _topic_indices(user):
    markers = (
        "A favor de la medida",
        "En contra de la medida",
        "Otra columna de B",
        "Matices de E",
    )
    result = []
    for line in user.splitlines():
        match = _LINE_RE.match(line)
        if match and any(marker in line for marker in markers):
            result.append(int(match.group(1)))
    return result


def _group_all(name="Tema de prueba"):
    def handler(kind, system, user, call):
        return {
            "topics": [
                {"name": name, "columns": _topic_indices(user)}
            ],
            "editorials": [],
            "cartoons": [],
            "news": [],
        }

    return handler


def _stance(user, *, question="¿Apoyas la medida?", yes_sources=None):
    lines = user.splitlines()
    columns = [line for line in lines if _LINE_RE.match(line)]
    yes = []
    no = []
    for line in columns:
        number = int(line.split(".", 1)[0])
        source = line.split("[", 1)[1].split("]", 1)[0]
        if yes_sources is not None:
            if source in yes_sources and "A favor de la medida" in line:
                yes.append({"n": number, "quote": "A favor de la medida"})
        elif "A favor de la medida" in line:
            yes.append({"n": number, "quote": "A favor de la medida"})
        if "En contra de la medida" in line:
            no.append({"n": number, "quote": "En contra de la medida"})
    fixed = next(
        (line for line in lines if line.startswith("Pregunta ya fijada")),
        None,
    )
    return {
        "question": question if fixed is None else fixed.split(": ", 1)[1],
        "yes_label": "A favor",
        "no_label": "En contra",
        "yes": yes,
        "no": no,
    }


def _default_handler(yes_sources=None):
    def handler(kind, system, user, call):
        if system == GROUP:
            return _group_all()(kind, system, user, call)
        return _stance(user, yes_sources=yes_sources)

    return handler


def _debate_dataset(conn, now=NOW):
    storage.sync_sources(
        conn,
        [
            _source_def("a", "A"),
            _source_def("b", "B"),
            _source_def("c", "C"),
            _source_def("d", "D"),
            _source_def("e", "E"),
        ],
    )
    items = {}
    items["a1"] = _seed(
        conn, "a", "a1", now=now, title="A favor de la medida uno"
    )
    items["a2"] = _seed(
        conn, "a", "a2", now=now, title="A favor de la medida dos"
    )
    items["b1"] = _seed(
        conn, "b", "b1", now=now, title="A favor de la medida tres"
    )
    items["b2"] = _seed(
        conn, "b", "b2", now=now, title="Otra columna de B"
    )
    items["c1"] = _seed(
        conn, "c", "c1", now=now, title="En contra de la medida uno"
    )
    items["d1"] = _seed(
        conn, "d", "d1", now=now, title="En contra de la medida dos"
    )
    items["e1"] = _seed(
        conn, "e", "e1", now=now, title="Matices de E uno"
    )
    items["e2"] = _seed(
        conn, "e", "e2", now=now, title="Matices de E dos"
    )
    for index in range(1, 10):
        _seed(
            conn,
            "e",
            f"relleno{index}",
            now=now,
            title=f"Relleno {index}",
        )
    return items


def _page(conn, settings, now, excluded=frozenset()):
    return debates.build_page(
        conn, settings, now, frozenset(excluded), set(), _names(conn),
        opinion.build_opinion(conn, settings, now, 1000, frozenset(excluded)),
    )


def _topic_id(conn, name=None):
    if name is None:
        row = conn.execute(
            "SELECT id FROM opinion_topics WHERE active = 1 ORDER BY id LIMIT 1"
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id FROM opinion_topics WHERE active = 1 AND name = ?",
            (name,),
        ).fetchone()
    return row["id"] if row is not None else None


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "laredaccion.sqlite")
    try:
        yield connection
    finally:
        connection.close()


# --- criterio 1: cita literal --------------------------------------------


def test_sin_cita_literal_la_postura_queda_unclear(conn):
    items = _debate_dataset(conn)

    def handler(kind, system, user, call):
        if system == GROUP:
            return _group_all()(kind, system, user, call)
        numbers = _indices(user)
        return {
            "question": "¿Apoyas la medida?",
            "yes_label": "A favor",
            "no_label": "En contra",
            "yes": [{"n": n, "quote": "palabras que no estan"} for n in numbers],
            "no": [],
        }

    assert debates.refresh(conn, FakeAI(handler), Settings(), NOW)
    row = conn.execute(
        "SELECT stance FROM opinion_columns WHERE article_id = ?",
        (items["a1"].id,),
    ).fetchone()
    assert row["stance"] == "unclear"


# --- criterio 2: dos yes del mismo medio no dan barra --------------------


def test_dos_yes_del_mismo_medio_no_lleva_barra(conn):
    _debate_dataset(conn)
    ai = FakeAI(_default_handler(yes_sources={"A"}))
    assert debates.refresh(conn, ai, Settings(), NOW)

    stances = {
        row["article_id"]: row["stance"]
        for row in conn.execute(
            "SELECT article_id, stance FROM opinion_columns"
        ).fetchall()
    }
    assert sorted(
        stance for stance in stances.values() if stance == "yes"
    ) == ["yes", "yes"]

    page = _page(conn, Settings(), NOW)
    assert len(page["topics"]) == 1
    topic = page["topics"][0]
    assert topic["debate"] is False
    assert topic["question"] is None
    assert all(column["stance"] is None for column in topic["columns"])


# --- criterio 3: índices inválidos o repetidos ---------------------------


def test_indices_invalidos_o_repetidos_no_rompen(conn):
    storage.sync_sources(
        conn, [_source_def(f"s{i}") for i in range(1, 7)]
    )
    for i in range(1, 7):
        _seed(conn, f"s{i}", str(i), title=f"Columna {i}")

    def number_of(user, title):
        for line in user.splitlines():
            if title in line:
                return int(line.split(".", 1)[0])
        raise AssertionError(f"no está {title} en el prompt")

    def handler(kind, system, user, call):
        n1 = number_of(user, "Columna 1")
        n2 = number_of(user, "Columna 2")
        n4 = number_of(user, "Columna 4")
        n5 = number_of(user, "Columna 5")
        return {
            "topics": [
                {
                    "name": "Uno",
                    "columns": [n1, n2, 99, str(n2), True, n1],
                },
                {"name": "Dos", "columns": [n2, n4, n5, n4]},
            ],
            "editorials": [],
            "cartoons": [],
            "news": ["x", number_of(user, "Columna 6")],
        }

    debates.refresh(conn, FakeAI(handler), Settings(), NOW)
    rows = conn.execute(
        """
        SELECT oc.article_id, t.name
        FROM opinion_columns oc
        LEFT JOIN opinion_topics t ON t.id = oc.topic_id
        ORDER BY oc.article_id
        """
    ).fetchall()
    by_name: dict[str, set[int]] = {}
    for row in rows:
        if row["name"] is not None:
            by_name.setdefault(row["name"], set()).add(row["article_id"])
    ids = {
        row["title"]: row["id"]
        for row in conn.execute("SELECT id, title FROM articles").fetchall()
    }
    assert by_name["Uno"] == {ids["Columna 1"], ids["Columna 2"]}
    assert by_name["Dos"] == {ids["Columna 4"], ids["Columna 5"]}


# --- criterio 4: tema gigante --------------------------------------------


def test_tema_gigante_se_repite_una_vez_y_se_descarta(conn):
    storage.sync_sources(
        conn, [_source_def(f"s{i}") for i in range(1, 7)]
    )
    for i in range(1, 7):
        _seed(conn, f"s{i}", str(i), title=f"Columna {i}")
    group_calls = []

    def handler(kind, system, user, call):
        group_calls.append(user)
        return {
            "topics": [
                {"name": "Gigante", "columns": [1, 2, 3, 4]}
            ],
            "editorials": [],
            "cartoons": [],
            "news": [],
        }

    debates.refresh(conn, FakeAI(handler), Settings(), NOW)
    assert len(group_calls) == 2
    assert conn.execute("SELECT COUNT(*) FROM opinion_topics").fetchone()[0] == 0


# --- criterio 5: emparejado y manual -------------------------------------


def test_emparejado_conserva_id_nombre_y_pregunta_y_lo_manual_sobrevive(conn):
    items = _debate_dataset(conn)
    settings = Settings()
    ai = FakeAI(_default_handler())
    assert debates.refresh(conn, ai, settings, NOW) is True
    topic_id = _topic_id(conn, "Tema de prueba")
    assert topic_id is not None
    row = conn.execute(
        "SELECT question, name FROM opinion_topics WHERE id = ?", (topic_id,)
    ).fetchone()
    assert row["question"] == "¿Apoyas la medida?"

    debates.set_stance(conn, topic_id, items["a1"].id, "no", QUESTION)
    later = NOW + timedelta(hours=6, minutes=1)
    nueva = _seed(
        conn,
        "a",
        "nueva",
        now=later,
        title="A favor de la medida nueva",
    )

    def handler(kind, system, user, call):
        if system == GROUP:
            return {
                "topics": [
                    {
                        "name": "Nombre que no manda",
                        "columns": _topic_indices(user),
                    }
                ],
                "editorials": [],
                "cartoons": [],
                "news": [],
            }
        assert "Pregunta ya fijada, no la cambies: ¿Apoyas la medida?" in user
        assert len(_indices(user)) == 1
        return _stance(user)

    assert debates.refresh(conn, FakeAI(handler), settings, later) is True
    still = conn.execute(
        "SELECT id, name, question FROM opinion_topics WHERE id = ?",
        (topic_id,),
    ).fetchone()
    assert still["id"] == topic_id
    assert still["name"] == "Tema de prueba"
    assert still["question"] == "¿Apoyas la medida?"
    manual = conn.execute(
        "SELECT stance, manual FROM opinion_columns WHERE article_id = ?",
        (items["a1"].id,),
    ).fetchone()
    assert manual["stance"] == "no"
    assert manual["manual"] == 1
    fresh = conn.execute(
        "SELECT stance FROM opinion_columns WHERE article_id = ?",
        (nueva.id,),
    ).fetchone()
    assert fresh["stance"] == "yes"


# --- criterio 6: fallo de IA ---------------------------------------------


def test_fallo_de_ia_conserva_lo_ultimo_y_no_repite_antes_de_every_min(conn):
    _debate_dataset(conn)
    settings = Settings()
    assert debates.refresh(conn, FakeAI(_default_handler()), settings, NOW)
    before = _page(conn, settings, NOW)
    assert before["topics"][0]["question"] == "¿Apoyas la medida?"

    def failing(kind, system, user, call):
        raise RuntimeError("IA caída")

    ai = FakeAI(failing)
    later = NOW + timedelta(hours=6, minutes=1)
    assert debates.refresh(conn, ai, settings, later) is False
    assert len(ai.calls) == 1
    after = _page(conn, settings, later)
    assert after["updated_at"] == before["updated_at"]
    assert after["topics"][0]["question"] == "¿Apoyas la medida?"

    early = later + timedelta(minutes=10)
    assert debates.refresh(conn, ai, settings, early) is False
    assert len(ai.calls) == 1


# --- criterio 8: excluidos y ventana recalculan la barra -----------------


def test_excluidos_y_ventana_recalculan_la_barra(conn):
    _debate_dataset(conn)
    settings = Settings()
    assert debates.refresh(conn, FakeAI(_default_handler()), settings, NOW)
    page = _page(conn, settings, NOW)
    topic = page["topics"][0]
    assert topic["debate"] is True
    assert topic["question"] == "¿Apoyas la medida?"
    assert {column["stance"] for column in topic["columns"]} >= {"yes", "no"}

    excluded_page = _page(conn, settings, NOW, excluded={"b"})
    excluded_topic = excluded_page["topics"][0]
    assert excluded_topic["debate"] is False
    assert excluded_topic["question"] is None
    assert all(
        column["stance"] is None for column in excluded_topic["columns"]
    )

    future = NOW + timedelta(hours=49)
    old_page = _page(conn, settings, future)
    assert old_page["topics"] == []
    assert old_page["n_columns"] == 0


# --- página: editoriales, viñetas y sueltos ------------------------------


def test_build_page_editoriales_vinetas_sueltos_y_firmas(conn):
    storage.sync_sources(
        conn,
        [
            _source_def("eldiario", "elDiario.es"),
            _source_def("okdiario", "OKDIARIO"),
            _source_def("publico", "Público"),
            _source_def("otro", "Otro"),
        ],
    )
    editorial_viejo = _seed(
        conn,
        "eldiario",
        "ed-viejo",
        seen=NOW - timedelta(hours=2),
        title="Editorial viejo",
        author="Editorial",
        url="https://www.eldiario.es/opinion/editorial-viejo",
    )
    editorial_nuevo = _seed(
        conn,
        "eldiario",
        "ed-nuevo",
        seen=NOW - timedelta(hours=1),
        title="Editorial nuevo",
        author="Editorial .",
        url="https://www.eldiario.es/opinion/editorial-nuevo",
    )
    editorial_ok = _seed(
        conn,
        "okdiario",
        "ed-ok",
        seen=NOW - timedelta(minutes=30),
        title="Editorial de OK",
        author="Editorial",
        url="https://okdiario.com/opinion/editorial-de-ok",
    )

    uuid = "12345678-1234-1234-1234-123456789abc"
    cartoon_one = _seed(
        conn,
        "eldiario",
        "c1",
        seen=NOW - timedelta(minutes=10),
        title="Viñeta uno",
        author="Manel Fontdevila",
        url="https://www.eldiario.es/vinetas/uno",
        image=f"https://static.eldiario.es/clip/{uuid}_recorte.jpg",
    )
    _seed(
        conn,
        "eldiario",
        "c2",
        seen=NOW - timedelta(minutes=20),
        title="Viñeta dos",
        author="Manel Fontdevila",
        url="https://www.eldiario.es/vinetas/dos",
        image=f"https://static.eldiario.es/clip/{uuid}_otro.jpg",
    )
    _seed(
        conn,
        "eldiario",
        "c3",
        seen=NOW - timedelta(minutes=5),
        title="Viñeta tres",
        author="Manel Fontdevila",
        url="https://www.eldiario.es/vinetas/tres",
        image=f"https://static.eldiario.es/clip/{uuid}_tercero.jpg",
    )
    cartoon_publico = _seed(
        conn,
        "publico",
        "cp",
        seen=NOW - timedelta(minutes=15),
        title="Viñeta de Público",
        author="Otra Pluma",
        url="https://www.publico.es/vinetas/otra",
        image="https://www.publico.es/files/square/uploads/2026/01/v.jpg",
    )
    _seed(
        conn,
        "publico",
        "sin-imagen",
        seen=NOW - timedelta(minutes=4),
        title="Viñeta sin imagen",
        author="Sin Imagen",
        url="https://www.publico.es/vinetas/sin-imagen",
        image="data:image/png;base64,xxx",
    )

    loose_one = _seed(
        conn,
        "otro",
        "l1",
        seen=NOW - timedelta(minutes=1),
        title="Suelta uno",
        author="Redacción",
    )
    loose_two = _seed(
        conn,
        "otro",
        "l2",
        seen=NOW - timedelta(minutes=2),
        title="Suelta dos",
        author="Juan Pérez .",
    )
    _seed(
        conn,
        "otro",
        "l3",
        seen=NOW - timedelta(minutes=3),
        title="Suelta tres",
        author="Autor Genérico",
    )
    news = _seed(
        conn,
        "otro",
        "news",
        seen=NOW,
        title="No es opinión",
        author="Pluma",
    )
    with conn:
        conn.execute(
            "INSERT INTO opinion_columns "
            "(article_id, topic_id, stance, manual, is_news) "
            "VALUES (?, NULL, NULL, 0, 1)",
            (news.id,),
        )

    page = _page(conn, Settings(), NOW)

    assert "editorials" not in page
    editorial_ids = {
        editorial_viejo.id,
        editorial_ok.id,
        editorial_nuevo.id,
    }
    assert editorial_ids.isdisjoint(
        {item["id"] for item in page["loose"]}
    )

    cartoons = {item["id"]: item for item in page["cartoons"]}
    assert cartoon_one.id in cartoons
    assert cartoon_publico.id in cartoons
    assert len(cartoons) == 3  # dos de Manel y una de Otra Pluma
    assert cartoons[cartoon_publico.id]["full_image"] == (
        "https://www.publico.es/uploads/2026/01/v.jpg"
    )
    assert cartoons[cartoon_one.id]["full_image"] == (
        f"https://static.eldiario.es/clip/{uuid}"
        "_source-aspect-ratio_default_0.jpg"
    )
    assert all(item["image"] for item in page["cartoons"])

    loose = {item["id"]: item for item in page["loose"]}
    assert loose_one.id in loose
    assert loose[loose_one.id]["author"] is None
    assert loose[loose_two.id]["author"] == "Juan Pérez"
    assert news.id not in loose
    assert all(
        item["id"] not in loose
        for item in page["cartoons"]
    )
    assert len(
        [item for item in page["loose"] if item["source_id"] == "otro"]
    ) <= 2


# --- API y administración -------------------------------------------------


class _FakePipeline:
    def __init__(self, config):
        self._config = config
        self.last_report = None

    def settings(self):
        return Settings()

    def trigger(self):
        pass


def _api_context(tmp_path):
    now = datetime.now(UTC)
    db_path = tmp_path / "laredaccion.sqlite"
    conn = storage.connect(db_path)
    try:
        _debate_dataset(conn, now=now)
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, "admin-secreto")
        user = accounts.create_user(
            conn, "usuario", "usuario@example.com", is_admin=False
        )
        accounts.set_password(conn, user.id, "usuario-secreto")
        assert debates.refresh(
            conn, FakeAI(_default_handler()), Settings(), now
        )
        topic_id = _topic_id(conn)
        article_id = conn.execute(
            "SELECT article_id FROM opinion_columns WHERE topic_id = ? "
            "ORDER BY article_id LIMIT 1",
            (topic_id,),
        ).fetchone()["article_id"]
    finally:
        conn.close()
    cfg = Config(
        sources=(),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    app = create_app(cfg, db_path, _FakePipeline(cfg), None)
    admin_client = TestClient(app)
    assert admin_client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": "admin-secreto"},
    ).status_code == 200
    user_client = TestClient(app)
    assert user_client.post(
        "/api/v1/auth/login",
        json={"login": "usuario", "password": "usuario-secreto"},
    ).status_code == 200
    return SimpleNamespace(
        db_path=db_path,
        admin=admin_client,
        user=user_client,
        anon=TestClient(app),
        topic_id=topic_id,
        article_id=article_id,
    )


def test_api_opinion_incluye_page_y_administracion(tmp_path):
    ctx = _api_context(tmp_path)

    page_response = ctx.anon.get("/api/v1/opinion")
    assert page_response.status_code == 200
    payload = page_response.json()
    assert "items" in payload and "page" in payload
    page = payload["page"]
    assert set(page) == {
        "updated_at",
        "n_columns",
        "n_sources",
        "topics",
        "cartoons",
        "loose",
    }
    topic = page["topics"][0]
    assert set(topic) == {
        "id",
        "name",
        "question",
        "debate",
        "yes_label",
        "no_label",
        "n_columns",
        "n_sources",
        "columns",
    }
    assert topic["debate"] is True
    assert topic["question"] == "¿Apoyas la medida?"
    assert set(topic["columns"][0]) == {
        "id",
        "title",
        "author",
        "source_id",
        "source_name",
        "summary",
        "image",
        "url",
        "first_seen",
        "stance",
    }

    assert ctx.anon.get("/api/v1/opinion-topics").status_code == 401
    assert ctx.user.get("/api/v1/opinion-topics").status_code == 403
    admin_response = ctx.admin.get("/api/v1/opinion-topics")
    assert admin_response.status_code == 200
    admin_item = admin_response.json()["items"][0]
    assert set(admin_item) == {
        "id",
        "name",
        "question",
        "yes_label",
        "no_label",
        "hidden",
        "debate",
        "columns",
    }
    assert set(admin_item["columns"][0]) == {
        "id",
        "title",
        "author",
        "source_name",
        "url",
        "stance",
        "manual",
    }

    hidden = ctx.admin.put(
        f"/api/v1/opinion-topics/{ctx.topic_id}",
        json={"hidden": True},
    )
    assert hidden.status_code == 200
    assert hidden.json()["items"][0]["hidden"] is True
    page_after = ctx.anon.get("/api/v1/opinion").json()["page"]
    assert page_after["topics"][0]["debate"] is False
    assert page_after["topics"][0]["question"] is None

    change = ctx.admin.put(
        f"/api/v1/opinion-topics/{ctx.topic_id}/columns/{ctx.article_id}",
        json={"stance": "no", "question": QUESTION},
    )
    assert change.status_code == 200
    changed = [
        column
        for column in change.json()["items"][0]["columns"]
        if column["id"] == ctx.article_id
    ][0]
    assert changed["stance"] == "no"
    assert changed["manual"] is True

    invalid = ctx.admin.put(
        f"/api/v1/opinion-topics/{ctx.topic_id}/columns/{ctx.article_id}",
        json={"stance": "quizás", "question": QUESTION},
    )
    assert invalid.status_code == 400
    assert ctx.admin.put(
        "/api/v1/opinion-topics/99999", json={"hidden": True}
    ).status_code == 404
    assert ctx.admin.put(
        f"/api/v1/opinion-topics/{ctx.topic_id}/columns/99999",
        json={"stance": "yes", "question": QUESTION},
    ).status_code == 404


# --- pipeline y configuración --------------------------------------------


def test_pipeline_cuenta_debates_como_cambio():
    now = datetime(2026, 12, 23, tzinfo=UTC)
    report = CycleReport(
        started=now,
        finished=now,
        fetched=(),
        failed=(),
        new_articles=0,
        enrich=models.EnrichStats(tagged=0, failed=0),
        cluster=models.ClusterStats(new_stories=0, joined=0, asked_ai=0),
        digest=False,
        purged=0,
        errors=(),
        debates=True,
    )
    assert Pipeline._changed(report)


def test_settings_yaml_trae_el_bloque_de_debates():
    config_dir = Path(__file__).resolve().parents[2] / "config"
    loaded = config.load_config(config_dir, {})
    rules = loaded.settings.debates
    assert rules.every_min == 60
    assert rules.min_new == 5
    assert rules.min_columns == 8
    assert rules.min_sources == 5
    assert rules.min_clear_ratio == 0.4
    assert rules.per_source == 15
    assert rules.max_columns == 300
    pairs = {(item["source_id"], item["author"]) for item in rules.cartoonists}
    assert ("eldiario", "Manel Fontdevila") in pairs
    assert ("eldiario", "Bernardo Vergara") in pairs
    assert ("okdiario", "Puebla") in pairs


# --- correcciones, temas que descansan y respuestas malas de la IA ---------


def _stance_row(conn, article_id):
    return conn.execute(
        "SELECT topic_id, stance, manual FROM opinion_columns "
        "WHERE article_id = ?",
        (article_id,),
    ).fetchone()


def _refresh_later(conn, handler, hours):
    later = NOW + timedelta(hours=hours, minutes=1)
    return debates.refresh(conn, FakeAI(handler), Settings(), later)


def _other_group(user):
    lines = [line for line in user.splitlines() if "Relleno" in line]
    return {
        "topics": [
            {"name": "Otro", "columns": [int(x.split(".")[0]) for x in lines]}
        ]
    }


def test_postura_en_los_dos_lados_queda_unclear(conn):
    items = _debate_dataset(conn)

    def handler(kind, system, user, call):
        answer = _default_handler()(kind, system, user, call)
        if system != GROUP:
            answer["no"] = answer["no"] + answer["yes"]
        return answer

    assert debates.refresh(conn, FakeAI(handler), Settings(), NOW)
    assert _stance_row(conn, items["a1"].id)["stance"] == "unclear"
    assert _stance_row(conn, items["c1"].id)["stance"] == "no"


def test_respuesta_vacia_de_la_ia_conserva_los_temas(conn):
    _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_default_handler()), Settings(), NOW)
    assert _refresh_later(conn, lambda *_: {}, 6) is False
    assert _topic_id(conn, "Tema de prueba") is not None


def test_un_tema_que_vuelve_conserva_ocultacion_y_correcciones(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_default_handler()), Settings(), NOW)
    topic_id = _topic_id(conn)
    debates.set_hidden(conn, topic_id, True)
    debates.set_stance(conn, topic_id, items["a1"].id, "no", QUESTION)

    # Los rellenos son del mismo medio: el grupo no llega a pedir posturas.
    def without_topic(kind, system, user, call):
        group = _other_group(user)
        group["topics"][0]["columns"] = group["topics"][0]["columns"][:5]
        return group

    assert _refresh_later(conn, without_topic, 6)
    assert _topic_id(conn, "Tema de prueba") is None
    assert _refresh_later(conn, _default_handler(), 13)
    assert _topic_id(conn, "Tema de prueba") == topic_id
    hidden = conn.execute(
        "SELECT hidden FROM opinion_topics WHERE id = ?", (topic_id,)
    ).fetchone()["hidden"]
    assert hidden == 1
    row = _stance_row(conn, items["a1"].id)
    assert (row["stance"], row["manual"]) == ("no", 1)


def test_lo_corregido_no_sale_de_su_tema_aunque_la_ia_lo_omita(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_default_handler()), Settings(), NOW)
    topic_id = _topic_id(conn)
    debates.set_stance(conn, topic_id, items["a1"].id, "no", QUESTION)

    def handler(kind, system, user, call):
        answer = _default_handler()(kind, system, user, call)
        if system == GROUP:
            omitted = next(
                int(line.split(".")[0])
                for line in user.splitlines()
                if "A favor de la medida uno" in line
            )
            answer["topics"][0]["columns"].remove(omitted)
        return answer

    _refresh_later(conn, handler, 6)
    row = _stance_row(conn, items["a1"].id)
    assert tuple(row) == (topic_id, "no", 1)


def test_correccion_a_otra_pregunta_no_se_arrastra(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_default_handler()), Settings(), NOW)
    debates.set_stance(conn, _topic_id(conn), items["a1"].id, "no", QUESTION)

    # Un tema distinto que solo comparte esa columna.
    def handler(kind, system, user, call):
        group = _other_group(user)
        columns = group["topics"][0]["columns"][:4]
        columns += [
            int(line.split(".")[0])
            for line in user.splitlines()
            if "A favor de la medida uno" in line
        ]
        return {"topics": [{"name": "Otro", "columns": columns}]}

    # Con una sola coincidencia de cinco no llega al 50 %: es un tema nuevo.
    assert _refresh_later(conn, handler, 6)
    row = _stance_row(conn, items["a1"].id)
    assert row["topic_id"] == _topic_id(conn, "Otro")
    assert (row["stance"], row["manual"]) == (None, 0)


def test_correccion_hecha_mientras_contesta_la_ia_no_se_pierde(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_default_handler()), Settings(), NOW)
    topic_id = _topic_id(conn)

    def handler(kind, system, user, call):
        debates.set_stance(conn, topic_id, items["a1"].id, "no", QUESTION)
        return _default_handler()(kind, system, user, call)

    _refresh_later(conn, handler, 6)
    row = _stance_row(conn, items["a1"].id)
    assert (row["stance"], row["manual"]) == ("no", 1)


def _without_bar(question=QUESTION):
    """Tema con pregunta pero sin barra: los «sí» son de un solo medio."""

    def handler(kind, system, user, call):
        if system == GROUP:
            return _group_all()(kind, system, user, call)
        return _stance(user, question=question, yes_sources={"A"})

    return handler


def _topic_question(conn):
    return conn.execute(
        "SELECT question FROM opinion_topics WHERE active = 1"
    ).fetchone()["question"]


def test_una_correccion_fija_la_pregunta_aunque_no_haya_barra(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_without_bar()), Settings(), NOW)
    debates.set_stance(
        conn, _topic_id(conn), items["a1"].id, "no", QUESTION
    )
    _refresh_later(conn, _without_bar("¿Debe retirarse la medida?"), 6)
    assert _topic_question(conn) == QUESTION
    assert _stance_row(conn, items["a1"].id)["stance"] == "no"


def test_correccion_durante_el_cambio_de_pregunta_conserva_la_vieja(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_without_bar()), Settings(), NOW)
    topic_id = _topic_id(conn)

    def handler(kind, system, user, call):
        if system != GROUP:
            debates.set_stance(
                conn, topic_id, items["a1"].id, "no", QUESTION
            )
        return _without_bar("¿Debe retirarse la medida?")(
            kind, system, user, call
        )

    _refresh_later(conn, handler, 6)
    assert _topic_question(conn) == QUESTION
    assert _stance_row(conn, items["a1"].id)["stance"] == "no"


def _add_filler(conn, now):
    """Columnas sueltas de otros medios: el tema no pasa de la mitad."""
    fillers = [f"r{number}" for number in range(10)]
    storage.sync_sources(
        conn, [_source_def(key, key.upper()) for key in [*"abcde", *fillers]]
    )
    for key in fillers:
        for number in range(2):
            _seed(
                conn, key, f"{key}-{number}", now=now,
                title=f"Asunto suelto {key} {number}",
            )


def test_al_cambiar_la_pregunta_se_anulan_las_posturas_no_recalculadas(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_without_bar()), Settings(), NOW)
    assert _stance_row(conn, items["a2"].id)["stance"] == "yes"
    extra = _seed(
        conn, "a", "extra", now=NOW, title="A favor de la medida extra",
        position=1,
    )
    with conn:
        conn.execute(
            "INSERT INTO opinion_columns (article_id, topic_id, stance) "
            "VALUES (?, ?, 'yes')",
            (extra.id, _topic_id(conn)),
        )
    _add_filler(conn, NOW)
    # Con un tope de dos por medio, una de las tres de A no se envía.
    base = Settings()
    settings = replace(
        base, debates=replace(base.debates, per_source=2, min_columns=6, min_sources=4)
    )
    later = NOW + timedelta(hours=6, minutes=1)
    question = "¿Debe retirarse la medida?"
    sent = []

    def handler(kind, system, user, call):
        if system != GROUP:
            sent.append(user)
            return {"question": question, "yes": [], "no": []}
        return _group_all()(kind, system, user, call)

    assert debates.refresh(conn, FakeAI(handler), settings, later)
    assert _topic_question(conn) == question
    assert len(_indices(sent[0])) < 9
    assert conn.execute(
        "SELECT COUNT(*) FROM opinion_columns WHERE stance = 'yes'"
    ).fetchone()[0] == 0


def test_muchas_columnas_nuevas_no_cambian_la_pregunta_con_barra(conn):
    _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_default_handler()), Settings(), NOW)
    assert _page(conn, Settings(), NOW)["topics"][0]["debate"] is True
    later = NOW + timedelta(hours=6, minutes=1)
    _add_filler(conn, later)
    for index in range(8):
        source = "abcd"[index % 4]
        _seed(
            conn, source, f"m{index}", now=later,
            title=f"Matices de E nueva {index}",
        )

    def handler(kind, system, user, call):
        if system != GROUP:
            assert f"Pregunta ya fijada, no la cambies: {QUESTION}" in user
            assert len(_indices(user)) == 8
        return _default_handler()(kind, system, user, call)

    assert debates.refresh(conn, FakeAI(handler), Settings(), later)
    assert _topic_question(conn) == QUESTION


def test_postura_elegida_para_otra_pregunta_se_rechaza(conn):
    items = _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_default_handler()), Settings(), NOW)
    with pytest.raises(debates.DebatesError, match="ha cambiado"):
        debates.set_stance(
            conn, _topic_id(conn), items["a1"].id, "no", "¿Otra pregunta?"
        )
    assert _stance_row(conn, items["a1"].id)["manual"] == 0


def test_respuesta_de_posturas_vacia_no_borra_la_pregunta(conn):
    _debate_dataset(conn)
    debates.refresh(conn, FakeAI(_without_bar()), Settings(), NOW)

    def handler(kind, system, user, call):
        if system != GROUP:
            return {}
        return _group_all()(kind, system, user, call)

    _refresh_later(conn, handler, 6)
    assert _topic_question(conn) == QUESTION


def test_una_cita_sacada_de_una_pregunta_no_prueba_postura():
    title = "El indulto: Ayuso vs. el fiscal general"
    summary = "¿Es un abuso de poder o la corrección de un abuso de poder? Escucha la serie."
    assert not debates.valid_quote("la corrección de un abuso", title, summary)
    assert not debates.valid_quote("Es un abuso de poder", title, summary)
    assert debates.valid_quote("Escucha la serie", title, summary)
    assert debates.valid_quote(
        "una cacicada", "¿Por qué? Es una cacicada", None
    )


# --- doble lectura --------------------------------------------------------


def _stances(conn, items):
    rows = conn.execute("SELECT article_id, stance FROM opinion_columns")
    by_id = {row["article_id"]: row["stance"] for row in rows}
    return {key: by_id.get(item.id) for key, item in items.items()}


@pytest.mark.parametrize("dissenting_read", [1, 2])
def test_una_lectura_en_contra_basta_para_quitar_la_postura(conn, dissenting_read):
    items = _debate_dataset(conn)

    def verifier(user, read):
        answer = _agree(user, read)
        if read == dissenting_read:
            answer["answers"][0]["stance"] = "unclear"
        return answer

    trusted = _stances_after(conn, FakeAI(_default_handler(), verifier), items)
    assert list(trusted.values()).count("yes") + list(trusted.values()).count("no") == (
        _claimed(items) - 1
    )


def _stances_after(conn, ai, items):
    assert debates.refresh(conn, ai, Settings(), NOW)
    return _stances(conn, items)


def _claimed(items):
    return sum(
        "A favor de la medida" in item.title or "En contra de la medida" in item.title
        for item in items.values()
    )


def test_la_comprobacion_no_revela_la_postura_y_relee_solo_las_dudosas(conn):
    items = _debate_dataset(conn)
    ai = FakeAI(_default_handler())
    _stances_after(conn, ai, items)
    assert len(ai.checks) == 2
    assert ai.checks[0].startswith(f"Pregunta: {QUESTION}")
    assert len(_indices(ai.checks[0])) == _claimed(items)


@pytest.mark.parametrize("answer", [{}, {"answers": None}])
def test_comprobacion_mal_formada_cuenta_como_fallo_y_se_reintenta(conn, answer):
    items = _debate_dataset(conn)
    ai = FakeAI(_default_handler(), lambda *_: answer)
    assert set(_stances_after(conn, ai, items).values()) == {None}


def test_lectura_que_se_contradice_no_confirma(conn):
    items = _debate_dataset(conn)

    def verifier(user, read):
        answers = _agree(user, read)["answers"]
        return {"answers": [{"n": item["n"], "stance": "unclear"} for item in answers] + answers}

    stances = _stances_after(conn, FakeAI(_default_handler(), verifier), items)
    assert not {"yes", "no"} & set(stances.values())


def test_si_falla_la_comprobacion_no_se_publica_ninguna_postura(conn):
    items = _debate_dataset(conn)

    def verifier(user, read):
        raise RuntimeError("sin red")

    stances = _stances_after(conn, FakeAI(_default_handler(), verifier), items)
    assert not {"yes", "no"} & set(stances.values())
