"""Pruebas de la sección Editorial y de la marca editorial en storage, sin red."""

import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from laredaccion import accounts, editorial, models, storage, userdata
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def _source_def(source_id, name):
    return models.SourceDef(
        id=source_id,
        name=name,
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _item(
    source_id,
    key,
    *,
    url=None,
    title=None,
    author=None,
    section=None,
    published_at=None,
):
    return models.RawItem(
        source_id=source_id,
        url=url or f"https://{source_id}.example/{key}",
        title=title or f"Titular {key}",
        summary=None,
        section=section,
        image=None,
        published_at=published_at,
        position=None,
        heading_level=None,
        author=author,
    )


def _seed(conn, source_id, key, *, now=NOW, **kwargs):
    outcome = models.FetchOutcome(
        ok=True, error=None, items=(_item(source_id, key, **kwargs),)
    )
    return storage.record_fetch(conn, source_id, outcome, now)[0]


def _flag(conn, article_id):
    return conn.execute(
        "SELECT editorial FROM articles WHERE id = ?", (article_id,)
    ).fetchone()["editorial"]


def _connect(tmp_path):
    return storage.connect(tmp_path / "laredaccion.sqlite")


def test_record_fetch_marca_editoriales_por_firma_url_y_seccion(tmp_path):
    conn = _connect(tmp_path)
    try:
        storage.sync_sources(
            conn,
            [_source_def("medio", "Medio"), _source_def("cope", "COPE")],
        )
        firma = _seed(conn, "medio", "firma", author="Editorial")
        url_editorial = _seed(
            conn,
            "medio",
            "url-editorial",
            url="https://medio.example/editorial/la-crisis",
        )
        url_opinion = _seed(
            conn,
            "medio",
            "url-opinion",
            url="https://medio.example/opinion/editorial-crisis",
        )
        seccion = _seed(
            conn,
            "cope",
            "seccion",
            section="Línea editorial",
            author="Redacción",
        )
        columna = _seed(
            conn,
            "medio",
            "columna",
            url="https://medio.example/opinion/columna",
            author="Ana Pérez",
        )

        assert _flag(conn, firma) == 1
        assert _flag(conn, url_editorial) == 1
        assert _flag(conn, url_opinion) == 1
        assert _flag(conn, seccion) == 1
        assert _flag(conn, columna) == 0
        row = conn.execute(
            "SELECT kind FROM articles WHERE id = ?", (firma,)
        ).fetchone()
        assert row["kind"] is None
    finally:
        conn.close()


def test_volver_a_descargar_una_url_recalcula_la_marca(tmp_path):
    conn = _connect(tmp_path)
    try:
        storage.sync_sources(conn, [_source_def("medio", "Medio")])
        article = _seed(conn, "medio", "pieza")
        assert _flag(conn, article) == 0

        again = NOW + timedelta(minutes=30)
        outcome = models.FetchOutcome(
            ok=True, error=None, items=(_item("medio", "pieza", author="Editorial"),)
        )
        assert storage.record_fetch(conn, "medio", outcome, again) == []

        assert _flag(conn, article) == 1
    finally:
        conn.close()


def test_migracion_cortada_a_mitad_se_repite_entera(tmp_path, monkeypatch):
    conn = _connect(tmp_path)
    storage.sync_sources(conn, [_source_def("medio", "Medio")])
    article = _seed(conn, "medio", "firma", author="Editorial")
    conn.executescript(
        "DROP INDEX articles_editorial; ALTER TABLE articles DROP COLUMN editorial;"
    )
    conn.close()

    def corte(_conn):
        raise RuntimeError("corte")

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_fill_editorial_marks", corte)
        with pytest.raises(RuntimeError):
            _connect(tmp_path)

    conn = _connect(tmp_path)
    try:
        assert _flag(conn, article) == 1
    finally:
        conn.close()


def test_set_page_meta_recalcula_la_marca_editorial(tmp_path):
    conn = _connect(tmp_path)
    try:
        storage.sync_sources(conn, [_source_def("medio", "Medio")])
        article_id = _seed(
            conn,
            "medio",
            "columna",
            url="https://medio.example/opinion/columna",
        )
        assert _flag(conn, article_id) == 0

        storage.set_page_meta(conn, article_id, "Editorial", None)

        assert _flag(conn, article_id) == 1
    finally:
        conn.close()


def test_update_source_recalcula_editorial_si_cambia_el_nombre(tmp_path):
    conn = _connect(tmp_path)
    try:
        storage.sync_sources(conn, [_source_def("elpais", "Otro")])
        article_id = _seed(
            conn,
            "elpais",
            "firma",
            author="El País",
            url="https://www.elpais.com/opinion/firma",
        )
        assert _flag(conn, article_id) == 0

        storage.update_source(conn, "elpais", None, None, name="El País")
        assert _flag(conn, article_id) == 1

        storage.update_source(conn, "elpais", None, None, name="Otro")
        assert _flag(conn, article_id) == 0
    finally:
        conn.close()


def test_migracion_base_sin_columna_editorial_rellena_la_marca(tmp_path):
    db_path = tmp_path / "antigua.sqlite"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, [_source_def("medio", "Medio")])
        editorial_id = _seed(conn, "medio", "firma", author="Editorial")
        columna_id = _seed(
            conn,
            "medio",
            "columna",
            author="Ana Pérez",
            url="https://medio.example/opinion/columna",
        )
        conn.executescript(
            """
            DROP INDEX IF EXISTS articles_editorial;
            ALTER TABLE articles DROP COLUMN editorial;
            """
        )
        conn.commit()
    finally:
        conn.close()

    conn = storage.connect(db_path)
    try:
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(articles)")
        }
        assert "editorial" in columns
        assert _flag(conn, editorial_id) == 1
        assert _flag(conn, columna_id) == 0
        index = conn.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'index' AND name = 'articles_editorial'"
        ).fetchone()
        assert index is not None
        assert "WHERE editorial = 1" in index["sql"]
    finally:
        conn.close()


def test_migracion_tolera_una_tabla_articles_muy_antigua(tmp_path):
    path = tmp_path / "minima.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            "CREATE TABLE articles (id INTEGER PRIMARY KEY, title TEXT)"
        )
        raw.execute("INSERT INTO articles (id, title) VALUES (1, 'Viejo')")
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(articles)")
        }
        assert "editorial" in columns
        assert _flag(conn, 1) == 0
    finally:
        conn.close()


def test_editorial_articles_lista_todo_sin_ventana_tope_ni_medio_unico(tmp_path):
    conn = _connect(tmp_path)
    try:
        storage.sync_sources(
            conn,
            [
                _source_def("a", "Diario A"),
                _source_def("b", "Diario B"),
                _source_def("apagado", "Apagado"),
                _source_def("quitado", "Quitado"),
            ],
        )
        seeded = []
        for index in range(12):
            source_id = "a" if index % 2 == 0 else "b"
            seen = NOW - timedelta(days=30 - index)
            article_id = _seed(
                conn,
                source_id,
                f"ed{index}",
                now=seen,
                author="Editorial",
                title=f"Editorial {index}",
            )
            seeded.append((article_id, seen))
        _seed(conn, "apagado", "ed-apagado", author="Editorial")
        storage.update_source(conn, "apagado", False, None)
        _seed(conn, "quitado", "ed-quitado", author="Editorial")
        storage.remove_source(conn, "quitado")
        _seed(
            conn,
            "a",
            "columna",
            now=NOW,
            author="Ana Pérez",
            url="https://a.example/opinion/columna",
        )

        rows, total = storage.editorial_articles(conn, 100, 0)

        expected_ids = [
            article_id
            for article_id, _seen in sorted(
                seeded, key=lambda pair: (pair[1], pair[0]), reverse=True
            )
        ]
        assert total == 12
        assert [article.id for article, _name in rows] == expected_ids
        assert {name for _article, name in rows} == {"Diario A", "Diario B"}
        assert sum(1 for article, _ in rows if article.source_id == "a") == 6

        page, page_total = storage.editorial_articles(conn, 5, 2)
        assert page_total == 12
        assert [article.id for article, _ in page] == expected_ids[2:7]

        none, none_total = storage.editorial_articles(conn, 0, 0)
        assert none == []
        assert none_total == 12

        excluded, excluded_total = storage.editorial_articles(
            conn, 100, 0, frozenset({"a"})
        )
        assert excluded_total == 6
        assert all(article.source_id == "b" for article, _ in excluded)

        built = editorial.build_editorials(conn, 5, 0)
        assert set(built) == {"items", "total"}
        assert built["total"] == 12
        assert [item["id"] for item in built["items"]] == expected_ids[:5]
        item = built["items"][0]
        assert set(item) == {
            "id",
            "title",
            "source_id",
            "source_name",
            "url",
            "first_seen",
            "date",
        }
        assert item["source_name"] in ("Diario A", "Diario B")
        assert item["first_seen"].endswith("+00:00")
        assert item["date"].endswith("+00:00")
    finally:
        conn.close()


def _api_context(tmp_path):
    defs = [_source_def("a", "Diario A"), _source_def("b", "Diario B")]
    db_path = tmp_path / "api.sqlite"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, defs)
        ids = {}
        for index in range(3):
            ids[f"a{index}"] = _seed(
                conn,
                "a",
                f"a{index}",
                now=NOW + timedelta(minutes=index),
                author="Editorial",
                title=f"Editorial A {index}",
            )
        ids["b0"] = _seed(
            conn,
            "b",
            "b0",
            now=NOW + timedelta(minutes=10),
            author="Editorial",
            title="Editorial B 0",
        )
        user = accounts.create_user(
            conn, "usuario", "usuario@example.com"
        )
        accounts.set_password(conn, user.id, "usuario-secreto")
        userdata.set_user_overrides(
            conn, user.id, {"excluded_sources": ["b"]}
        )
    finally:
        conn.close()
    config = Config(
        sources=tuple(defs),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    app = create_app(config, db_path, _Pipeline(config), None)
    user_client = TestClient(app)
    assert user_client.post(
        "/api/v1/auth/login",
        json={"login": "usuario", "password": "usuario-secreto"},
    ).status_code == 200
    return SimpleNamespace(
        anon=TestClient(app), user=user_client, ids=ids
    )


class _Pipeline:
    def __init__(self, config):
        self._config = config
        self.last_report = None

    def settings(self):
        return self._config.settings

    def trigger(self):
        pass


def test_api_editorial_paginacion_validacion_y_exclusion(tmp_path):
    ctx = _api_context(tmp_path)

    response = ctx.anon.get("/api/v1/editorial")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"items", "total"}
    assert payload["total"] == 4
    for item in payload["items"]:
        assert set(item) == {
            "id",
            "title",
            "source_id",
            "source_name",
            "url",
            "first_seen",
            "date",
        }
        assert item["first_seen"].endswith("+00:00")
        assert item["date"].endswith("+00:00")

    page = ctx.anon.get("/api/v1/editorial?limit=2&offset=1").json()
    assert page["total"] == 4
    assert len(page["items"]) == 2
    assert [item["title"] for item in page["items"]] == [
        "Editorial A 2",
        "Editorial A 1",
    ]

    for query in ("limit=0", "limit=201", "offset=-1", "limit=x"):
        assert ctx.anon.get(f"/api/v1/editorial?{query}").status_code == 400

    filtered = ctx.user.get("/api/v1/editorial").json()
    assert filtered["total"] == 3
    assert all(item["source_id"] == "a" for item in filtered["items"])


def test_editorial_articles_ordena_por_la_fecha_del_editorial_y_trae_date(
    tmp_path,
):
    conn = _connect(tmp_path)
    try:
        storage.sync_sources(conn, [_source_def("a", "Diario A")])
        recogido_tarde = _seed(
            conn,
            "a",
            "viejo",
            now=NOW,
            author="Editorial",
            title="Editorial viejo",
            published_at=NOW - timedelta(days=5),
        )
        normal = _seed(
            conn,
            "a",
            "normal",
            now=NOW - timedelta(days=2),
            author="Editorial",
            title="Editorial normal",
        )

        rows, total = storage.editorial_articles(conn, 10, 0)
        assert total == 2
        assert [article.id for article, _ in rows] == [normal, recogido_tarde]

        built = editorial.build_editorials(conn, 10, 0)
        by_id = {item["id"]: item for item in built["items"]}
        assert built["items"][0]["id"] == normal
        assert by_id[recogido_tarde]["date"] == (
            NOW - timedelta(days=5)
        ).isoformat()
        assert by_id[recogido_tarde]["first_seen"] == NOW.isoformat()
        assert by_id[normal]["date"] == (NOW - timedelta(days=2)).isoformat()
    finally:
        conn.close()


def test_editorial_articles_quita_repetidos_a_menos_de_24_horas(tmp_path):
    conn = _connect(tmp_path)
    try:
        storage.sync_sources(
            conn,
            [
                _source_def("a", "Diario A"),
                _source_def("b", "Diario B"),
            ],
        )
        primero = _seed(
            conn,
            "a",
            "dup1",
            now=NOW,
            author="Editorial",
            title="Editorial: la crisis",
        )
        segundo = _seed(
            conn,
            "a",
            "dup2",
            now=NOW + timedelta(hours=3),
            author="Editorial",
            title="  editorial: la crisis  ",
        )
        tercero = _seed(
            conn,
            "a",
            "dup3",
            now=NOW + timedelta(hours=30),
            author="Editorial",
            title="editorial: la crisis",
        )
        otro_medio = _seed(
            conn,
            "b",
            "otro",
            now=NOW + timedelta(hours=1),
            author="Editorial",
            title="editorial: la crisis",
        )

        rows, total = storage.editorial_articles(conn, 10, 0)
        assert total == 3
        assert [article.id for article, _ in rows] == [
            tercero,
            otro_medio,
            primero,
        ]
        assert segundo not in [article.id for article, _ in rows]

        page, page_total = storage.editorial_articles(conn, 2, 1)
        assert page_total == 3
        assert [article.id for article, _ in page] == [otro_medio, primero]

        built = editorial.build_editorials(conn, 10, 0)
        assert built["total"] == 3
        assert [item["id"] for item in built["items"]] == [
            tercero,
            otro_medio,
            primero,
        ]
    finally:
        conn.close()
