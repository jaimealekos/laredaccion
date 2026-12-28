"""Pruebas del módulo de agrupación de artículos en historias."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import clusterer, models, storage
from laredaccion.ai_client import AIError
from laredaccion.config import ClusterParams

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _source(source_id="uno", name="Uno"):
    return models.SourceDef(
        id=source_id,
        name=name,
        category="general",
        home_url="https://uno.example",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )


def _unit(*values):
    array = np.asarray(values, dtype=np.float32)
    return array / np.linalg.norm(array)


def _insert(conn, entries, now=NOW):
    """Guarda artículos enriquecidos a partir de (slug, vector, título)."""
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
        for slug, _vector, title in entries
    )
    outcome = models.FetchOutcome(ok=True, error=None, items=items)
    article_ids = storage.record_fetch(conn, "uno", outcome, now)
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
                embedding=np.asarray(vector, dtype=np.float32),
            )
            for article_id, (_slug, vector, _title) in zip(article_ids, entries)
        ],
    )
    return storage.articles_by_ids(conn, article_ids)


class FakeAI:
    """IA falsa: devuelve respuestas preparadas y registra las llamadas."""

    def __init__(self, responses=()):
        self._responses = list(responses)
        self.calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.calls.append(
            {"kind": kind, "system": system, "user": user, "max_tokens": max_tokens}
        )
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def embed(self, kind, texts):
        raise AssertionError("clusterer no debe pedir embeddings")


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    storage.sync_sources(connection, [_source()])
    yield connection
    connection.close()


def _story_count(conn):
    return conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]


def _create_story(conn, slug, vector, title, now=NOW):
    article = _insert(conn, [(slug, vector, title)], now=now)[0]
    return storage.create_story(conn, article), article


def _make_story(conn, entries, now=NOW):
    """Crea una historia con todos los artículos de `entries`."""
    articles = _insert(conn, entries, now=now)
    story_id = storage.create_story(
        conn, storage.articles_by_ids(conn, [articles[0].id])[0]
    )
    for article in articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    return story_id, articles


def _tilted_story(conn, prefix, angle, now=NOW):
    """Historia de 8 miembros (7 en u y 1 en su perpendicular)."""
    u = _unit(np.cos(angle), np.sin(angle))
    v = _unit(-np.sin(angle), np.cos(angle))
    entries = [
        (f"{prefix}{index}", u, f"{prefix} u {index}") for index in range(7)
    ]
    entries.append((f"{prefix}v", v, f"{prefix} v"))
    return _make_story(conn, entries, now=now)[0]


def test_decide_usa_los_umbrales_por_defecto():
    params = ClusterParams()

    assert params.same_threshold == 0.85
    assert params.doubt_threshold == 0.60
    assert params.merge_threshold == 0.68
    assert params.min_coherence == 0.62
    assert clusterer.decide(0.85, params) == "same"
    assert clusterer.decide(0.70, params) == "doubt"
    assert clusterer.decide(0.60, params) == "doubt"
    assert clusterer.decide(0.50, params) == "new"
    assert clusterer.decide(params.same_threshold, params) == "same"
    assert clusterer.decide(params.doubt_threshold, params) == "doubt"


def test_un_tema_distinto_nunca_se_acepta_sin_preguntar_a_la_ia():
    params = ClusterParams()
    story = models.StoryRef(
        id=1,
        title="Historia",
        centroid=_unit(1.0, 0.0),
        updated_at=NOW,
        topic="sucesos",
    )
    same_topic = models.Article(
        id=1, source_id="uno", url="https://uno.example/1", title="Titular",
        summary=None, section=None, image=None, published_at=None,
        first_seen=NOW, last_seen=NOW, topic="sucesos", subtopic=None,
        entities=(), kind="noticia", scope="espana",
        embedding=_unit(1.0, 0.0), story_id=None,
    )
    other_topic = models.Article(**{**same_topic.__dict__, "topic": "deportes"})

    assert clusterer.decide_for(same_topic, story, 0.95, params) == "same"
    assert clusterer.decide_for(other_topic, story, 0.95, params) == "doubt"


def test_build_same_prompt_numera_los_pares_desde_cero():
    first = models.Article(
        id=1,
        source_id="uno",
        url="https://uno.example/uno",
        title="Titular uno",
        summary=None,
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
    second = models.Article(
        **{**first.__dict__, "id": 2, "url": "https://uno.example/dos",
           "title": "Titular dos"}
    )
    story_a = models.StoryRef(
        id=10, title="Historia A", centroid=_unit(1.0, 0.0), updated_at=NOW
    )
    story_b = models.StoryRef(
        id=20, title="Historia B", centroid=_unit(0.0, 1.0), updated_at=NOW
    )

    system, user = clusterer.build_same_prompt(
        [(first, story_a), (second, story_b)]
    )

    assert "mismo hecho concreto" in system
    assert "mismo protagonista" in system
    assert "0. Titular (tema: sociedad): Titular uno | Historia: Historia A" in user
    assert "1. Titular (tema: sociedad): Titular dos | Historia: Historia B" in user
    assert '"same"' in user


def test_parse_same_response_lee_numeros_de_pares():
    assert clusterer.parse_same_response({"same": [0, 2]}, 3) == [True, False, True]
    assert clusterer.parse_same_response({"same": []}, 2) == [False, False]


def test_parse_same_response_ignora_fuera_de_rango_booleanos_y_textos():
    # El modelo se descuadró el 02/12 devolviendo booleanos de más.
    data = {"same": [True, False, "1", 5, -1, 1]}
    assert clusterer.parse_same_response(data, 3) == [False, True, False]
    assert clusterer.parse_same_response({}, 2) == [False, False]
    assert clusterer.parse_same_response({"same": None}, 2) == [False, False]


def test_vectores_casi_iguales_comparten_historia_sin_ia(conn):
    _insert(
        conn,
        [
            ("uno", _unit(1.0, 0.0), "Uno"),
            ("dos", _unit(0.95, np.sqrt(1 - 0.95**2)), "Dos"),
        ],
    )
    fake = FakeAI()

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(new_stories=1, joined=1, asked_ai=0)
    assert fake.calls == []
    assert _story_count(conn) == 1
    assert conn.execute(
        "SELECT COUNT(DISTINCT story_id) FROM articles"
    ).fetchone()[0] == 1


def test_vectores_ortogonales_crean_dos_historias(conn):
    _insert(
        conn,
        [
            ("uno", _unit(1.0, 0.0), "Uno"),
            ("dos", _unit(0.0, 1.0), "Dos"),
        ],
    )
    fake = FakeAI()

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(new_stories=2, joined=0, asked_ai=0)
    assert fake.calls == []
    assert _story_count(conn) == 2


def test_duda_consultada_a_la_ia_y_aceptada(conn):
    _insert(
        conn,
        [
            ("uno", _unit(1.0, 0.0), "Uno"),
            ("dos", _unit(0.7, np.sqrt(1 - 0.7**2)), "Dos"),
        ],
    )
    fake = FakeAI([{"same": [0]}])

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(new_stories=1, joined=1, asked_ai=1)
    assert len(fake.calls) == 1
    assert fake.calls[0]["kind"] == "cluster"
    assert _story_count(conn) == 1


def test_error_de_ia_separa_el_dudoso_sin_propagar(conn):
    _insert(
        conn,
        [
            ("uno", _unit(1.0, 0.0), "Uno"),
            ("dos", _unit(0.6, np.sqrt(1 - 0.6**2)), "Dos"),
        ],
    )
    fake = FakeAI([AIError("caída simulada")])

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(new_stories=2, joined=0, asked_ai=1)
    assert _story_count(conn) == 2


def test_historia_fuera_de_ventana_no_recibe_articulos(conn):
    old_now = NOW - timedelta(hours=72)
    old_article = _insert(
        conn, [("vieja", _unit(1.0, 0.0), "Vieja")], now=old_now
    )[0]
    storage.create_story(conn, old_article)
    _insert(conn, [("nueva", _unit(1.0, 0.0), "Nueva")], now=NOW)

    stats = clusterer.cluster_pending(conn, FakeAI(), ClusterParams(), NOW)

    assert stats == models.ClusterStats(new_stories=1, joined=0, asked_ai=0)
    assert _story_count(conn) == 2


def test_tres_casi_iguales_en_un_ciclo_forman_una_historia(conn):
    _insert(
        conn,
        [
            ("uno", _unit(1.0, 0.0), "Uno"),
            ("dos", _unit(0.99, 0.14), "Dos"),
            ("tres", _unit(0.98, 0.199), "Tres"),
        ],
    )
    fake = FakeAI()

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(new_stories=1, joined=2, asked_ai=0)
    assert fake.calls == []
    assert _story_count(conn) == 1


def test_los_dudosos_se_preguntan_en_lotes_de_treinta(conn):
    entries = [("base", _unit(1.0, 0.0), "Base")]
    entries.extend(
        (f"duda{i}", _unit(0.7, np.sqrt(1 - 0.7**2)), f"Duda {i}")
        for i in range(31)
    )
    _insert(conn, entries)
    fake = FakeAI([{"same": list(range(30))}, {"same": [0]}])

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(
        new_stories=1, joined=31, asked_ai=31, merged=0
    )
    assert len(fake.calls) == 2
    assert _story_count(conn) == 1


def _three_dimensional_pair():
    """Dos vectores con coseno 0,62 con H y 0,9 entre ellos."""
    h = _unit(1.0, 0.0, 0.0)
    perpendicular = np.sqrt(1 - 0.62**2)
    a = _unit(0.62, perpendicular, 0.0)
    cos_phi = (0.9 - 0.62**2) / perpendicular**2
    b = _unit(
        0.62,
        perpendicular * cos_phi,
        perpendicular * np.sqrt(1 - cos_phi**2),
    )
    return h, a, b


def test_dudosos_rechazados_del_mismo_hecho_forman_una_historia(conn):
    h, a, b = _three_dimensional_pair()
    previous_id = _create_story(conn, "previa", h, "Historia previa")[0]
    _insert(conn, [("a", a, "A"), ("b", b, "B")])
    fake = FakeAI([{"same": []}])

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(
        new_stories=1, joined=1, asked_ai=2, merged=0
    )
    story_ids = {
        row["story_id"]
        for row in conn.execute(
            "SELECT story_id FROM articles WHERE title IN ('A', 'B')"
        )
    }
    assert len(story_ids) == 1
    assert previous_id not in story_ids
    assert _story_count(conn) == 2


def test_error_de_ia_tambien_junta_los_dudosos_del_mismo_hecho(conn):
    h, a, b = _three_dimensional_pair()
    previous_id = _create_story(conn, "previa", h, "Historia previa")[0]
    _insert(conn, [("a", a, "A"), ("b", b, "B")])
    fake = FakeAI([AIError("caída simulada")])

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(
        new_stories=1, joined=1, asked_ai=2, merged=0
    )
    story_ids = {
        row["story_id"]
        for row in conn.execute(
            "SELECT story_id FROM articles WHERE title IN ('A', 'B')"
        )
    }
    assert len(story_ids) == 1
    assert previous_id not in story_ids
    assert _story_count(conn) == 2


def test_merge_duplicates_fusiona_con_confirmacion(conn):
    a_vector = _unit(1.0, 0.0)
    b_vector = _unit(0.95, np.sqrt(1 - 0.95**2))
    keep_id, _ = _create_story(
        conn, "a", a_vector, "Historia A", now=NOW - timedelta(hours=1)
    )
    drop_id, _ = _create_story(
        conn, "b", b_vector, "Historia B", now=NOW
    )
    fake = FakeAI([{"same": [0]}])

    merged = clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW)

    assert merged == 1
    assert len(fake.calls) == 1
    assert fake.calls[0]["kind"] == "merge"
    assert "Historia A: Historia A | Historia B: Historia B" in (
        fake.calls[0]["user"]
    )
    assert _story_count(conn) == 1
    row = conn.execute(
        "SELECT first_seen, updated_at, n_articles, centroid "
        "FROM stories WHERE id = ?",
        (keep_id,),
    ).fetchone()
    assert row["n_articles"] == 2
    assert row["first_seen"] == (NOW - timedelta(hours=1)).isoformat()
    assert row["updated_at"] == NOW.isoformat()
    expected = _unit(a_vector + b_vector)
    assert np.allclose(models.blob_to_vec(row["centroid"]), expected, atol=1e-5)
    assert (
        conn.execute("SELECT COUNT(*) FROM stories WHERE id = ?", (drop_id,))
        .fetchone()[0]
        == 0
    )
    assert {
        row["story_id"]
        for row in conn.execute("SELECT story_id FROM articles")
    } == {keep_id}


def test_merge_duplicates_rechazado_no_se_vuelve_a_preguntar(conn):
    a_vector = _unit(1.0, 0.0)
    b_vector = _unit(0.95, np.sqrt(1 - 0.95**2))
    keep_id, _ = _create_story(conn, "a", a_vector, "Historia A")
    drop_id, _ = _create_story(conn, "b", b_vector, "Historia B")
    fake = FakeAI([{"same": []}])

    first = clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW)

    assert first == 0
    assert _story_count(conn) == 2
    assert storage.merge_rejections(conn) == {(keep_id, drop_id)}

    second_ai = FakeAI()
    second = clusterer.merge_duplicates(
        conn, second_ai, ClusterParams(), NOW
    )

    assert second == 0
    assert second_ai.calls == []


def test_merge_duplicates_no_pregunta_por_debajo_del_umbral(conn):
    _create_story(conn, "a", _unit(1.0, 0.0), "Historia A")
    _create_story(
        conn, "b", _unit(0.6, np.sqrt(1 - 0.6**2)), "Historia B"
    )
    fake = FakeAI()

    assert ClusterParams().merge_threshold == 0.68
    assert clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW) == 0
    assert fake.calls == []


def test_merge_duplicates_ignora_historias_fuera_de_ventana(conn):
    _create_story(
        conn,
        "vieja",
        _unit(1.0, 0.0),
        "Historia vieja",
        now=NOW - timedelta(hours=72),
    )
    _create_story(conn, "nueva", _unit(1.0, 0.0), "Historia nueva")
    fake = FakeAI()

    assert clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW) == 0
    assert fake.calls == []


def test_merge_duplicates_tres_iguales_no_pierde_articulos(conn):
    _create_story(conn, "a", _unit(1.0, 0.0), "Historia A")
    _create_story(
        conn, "b", _unit(0.99, np.sqrt(1 - 0.99**2)), "Historia B"
    )
    _create_story(
        conn, "c", _unit(0.98, np.sqrt(1 - 0.98**2)), "Historia C"
    )
    fake = FakeAI([{"same": [0, 1, 2]}])

    merged = clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW)

    assert merged == 2
    assert len(fake.calls) == 1
    assert _story_count(conn) == 1
    story_ids = [
        row["story_id"] for row in conn.execute("SELECT story_id FROM articles")
    ]
    assert len(story_ids) == 3
    assert all(story_id is not None for story_id in story_ids)
    assert len(set(story_ids)) == 1


def test_el_dudoso_se_pregunta_con_varios_titulares_de_la_historia(conn):
    story_id, _ = _create_story(conn, "uno", _unit(1.0, 0.0), "Uno")
    extra = _insert(
        conn, [("uno-bis", _unit(1.0, 0.0), "Uno bis")],
        now=NOW + timedelta(minutes=5),
    )[0]
    storage.assign_story(conn, extra.id, story_id)
    _insert(
        conn,
        [("dos", _unit(0.6, np.sqrt(1 - 0.6**2)), "Dos")],
        now=NOW + timedelta(minutes=10),
    )
    fake = FakeAI([{"same": []}])

    clusterer.cluster_pending(conn, fake, ClusterParams(), NOW + timedelta(minutes=10))

    assert (
        "0. Titular (tema: sociedad): Dos | Historia (tema: sociedad): Uno / Uno bis"
        in fake.calls[0]["user"]
    )


def test_la_fusion_se_pregunta_con_varios_titulares_de_cada_historia(conn):
    keep_id, _ = _create_story(
        conn, "a", _unit(1.0, 0.0), "Historia A", now=NOW - timedelta(hours=1)
    )
    extra = _insert(conn, [("a2", _unit(1.0, 0.0), "Otro de A")])[0]
    storage.assign_story(conn, extra.id, keep_id)
    _create_story(conn, "b", _unit(0.95, np.sqrt(1 - 0.95**2)), "Historia B")
    fake = FakeAI([{"same": []}])

    clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW)

    assert (
        "0. Historia A: Historia A / Otro de A | Historia B: Historia B"
        in fake.calls[0]["user"]
    )


def test_un_tema_distinto_con_vector_identico_pasa_por_la_ia(conn):
    first = _insert(conn, [("uno", _unit(1.0, 0.0), "Uno")])[0]
    storage.create_story(conn, first)
    other = _insert(
        conn,
        [("dos", _unit(1.0, 0.0), "Dos")],
        now=NOW + timedelta(minutes=5),
    )[0]
    with conn:
        conn.execute(
            "UPDATE articles SET topic = 'deportes' WHERE id = ?", (other.id,)
        )
    fake = FakeAI([{"same": []}, {"same": []}])

    clusterer.cluster_pending(
        conn, fake, ClusterParams(), NOW + timedelta(minutes=5)
    )

    assert fake.calls, "el tema distinto debe preguntarse a la IA"
    assert _story_count(conn) == 2


def test_merge_duplicates_salta_una_historia_borrada_entre_medias(conn, monkeypatch):
    first = _insert(conn, [("a", _unit(1.0, 0.0), "Uno")])[0]
    second = _insert(
        conn, [("b", _unit(1.0, 0.0), "Dos")], now=NOW + timedelta(minutes=1)
    )[0]
    storage.create_story(conn, first)
    storage.create_story(conn, second)
    fake = FakeAI([{"same": [0]}])

    def borrada(conn_, keep_id, drop_id):
        raise KeyError(f"Historia {drop_id} no existe")

    monkeypatch.setattr(storage, "merge_stories", borrada)
    assert clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW) == 0


def test_merge_duplicates_umbral_0_685_pregunta_a_la_ia(conn):
    _create_story(conn, "a", _unit(1.0, 0.0), "Historia A")
    _create_story(
        conn, "b", _unit(0.685, np.sqrt(1 - 0.685**2)), "Historia B"
    )
    fake = FakeAI([{"same": [0]}])

    assert clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW) == 1
    assert len(fake.calls) == 1
    assert "mismo anuncio" in fake.calls[0]["system"]
    assert "rueda de prensa" in fake.calls[0]["system"]
    assert _story_count(conn) == 1


def test_merge_duplicates_reconsidera_un_rechazo_si_la_historia_cambia(conn):
    first, _ = _create_story(
        conn, "a", _unit(1.0, 0.0), "Historia A", now=NOW - timedelta(hours=1)
    )
    second, _ = _create_story(
        conn, "b", _unit(0.9, np.sqrt(1 - 0.9**2)), "Historia B", now=NOW
    )
    rejected = FakeAI([{"same": []}])
    assert (
        clusterer.merge_duplicates(conn, rejected, ClusterParams(), NOW) == 0
    )
    assert storage.merge_rejections(conn) == {(first, second)}

    later = NOW + timedelta(minutes=10)
    extra_a = _insert(
        conn,
        [("a2", _unit(1.0, 0.0), "Historia A bis")],
        now=later,
    )[0]
    extra_b = _insert(
        conn,
        [("b2", _unit(0.9, np.sqrt(1 - 0.9**2)), "Historia B bis")],
        now=later,
    )[0]
    storage.assign_story(conn, extra_a.id, first)
    storage.assign_story(conn, extra_b.id, second)
    accepted = FakeAI([{"same": [0]}])

    merged = clusterer.merge_duplicates(
        conn, accepted, ClusterParams(), later
    )

    assert merged == 1
    assert len(accepted.calls) == 1
    assert _story_count(conn) == 1


def test_rechazo_renovado_no_se_repite_hasta_que_cambie_la_historia(conn):
    first, _ = _create_story(
        conn, "a", _unit(1.0, 0.0), "Historia A", now=NOW - timedelta(hours=1)
    )
    second, _ = _create_story(
        conn, "b", _unit(0.9, np.sqrt(1 - 0.9**2)), "Historia B", now=NOW
    )
    rejected = FakeAI([{"same": []}])
    clusterer.merge_duplicates(conn, rejected, ClusterParams(), NOW)

    later = NOW + timedelta(minutes=10)
    extra_a = _insert(
        conn,
        [("a2", _unit(1.0, 0.0), "Historia A bis")],
        now=later,
    )[0]
    extra_b = _insert(
        conn,
        [("b2", _unit(0.9, np.sqrt(1 - 0.9**2)), "Historia B bis")],
        now=later,
    )[0]
    storage.assign_story(conn, extra_a.id, first)
    storage.assign_story(conn, extra_b.id, second)
    again = FakeAI([{"same": []}])
    clusterer.merge_duplicates(conn, again, ClusterParams(), later)
    assert len(again.calls) == 1
    assert storage.merge_rejection_times(conn)[(first, second)] == later

    untouched = FakeAI()
    clusterer.merge_duplicates(
        conn, untouched, ClusterParams(), later + timedelta(minutes=1)
    )
    assert untouched.calls == []


def test_merge_duplicates_une_componentes_transitivos(conn):
    first, _ = _create_story(conn, "a", _unit(1.0, 0.0), "Historia A")
    second, _ = _create_story(
        conn,
        "b",
        _unit(np.cos(np.radians(20)), np.sin(np.radians(20))),
        "Historia B",
    )
    third, _ = _create_story(
        conn,
        "c",
        _unit(np.cos(np.radians(40)), np.sin(np.radians(40))),
        "Historia C",
    )
    fake = FakeAI([{"same": [0, 1]}])

    merged = clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW)

    assert merged == 2
    assert _story_count(conn) == 1
    assert storage.merge_rejections(conn) == set()
    assert {
        row["story_id"]
        for row in conn.execute("SELECT story_id FROM articles")
    } == {first}
    assert third != first


def test_merge_en_ciclo_no_toca_historias_sin_articulos_nuevos(conn):
    old = NOW - timedelta(hours=2)
    _create_story(conn, "a", _unit(1.0, 0.0), "Historia A", now=old)
    _create_story(
        conn,
        "b",
        _unit(0.95, np.sqrt(1 - 0.95**2)),
        "Historia B",
        now=old,
    )
    fake = FakeAI()

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=0, merged=0
    )
    assert fake.calls == []


def test_rechazo_no_caduca_si_solo_cambia_una_historia(conn):
    first, _ = _create_story(
        conn, "a", _unit(1.0, 0.0), "Historia A", now=NOW - timedelta(hours=1)
    )
    second, _ = _create_story(
        conn, "b", _unit(0.9, np.sqrt(1 - 0.9**2)), "Historia B", now=NOW
    )
    rejected = FakeAI([{"same": []}])
    clusterer.merge_duplicates(conn, rejected, ClusterParams(), NOW)

    later = NOW + timedelta(minutes=10)
    extra = _insert(
        conn,
        [("b2", _unit(0.9, np.sqrt(1 - 0.9**2)), "Historia B bis")],
        now=later,
    )[0]
    storage.assign_story(conn, extra.id, second)
    untouched = FakeAI()

    merged = clusterer.merge_duplicates(
        conn, untouched, ClusterParams(), later
    )
    assert merged == 0
    assert untouched.calls == []
    assert storage.merge_rejection_times(conn)[(first, second)] == NOW


def test_merge_duplicates_usa_los_titulares_mas_parecidos_a_su_vector(conn):
    keep_id, _ = _make_story(
        conn,
        [
            ("a1", _unit(1.0, 0.0), "A1"),
            ("a2", _unit(1.0, 0.0), "A2"),
            ("a3", _unit(1.0, 0.0), "A3"),
            ("lejos", _unit(0.0, 1.0), "Lejana"),
        ],
        now=NOW - timedelta(hours=1),
    )
    _create_story(conn, "b", _unit(1.0, 0.0), "Historia B")
    fake = FakeAI([{"same": []}])

    assert clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW) == 0
    user = fake.calls[0]["user"]
    assert "Historia A: A1 / A2 / A3 | Historia B: Historia B" in user
    assert "Lejana" not in user
    assert "reacciones" in fake.calls[0]["system"]
    assert "abandono del hemiciclo" in fake.calls[0]["system"]
    assert keep_id is not None


def test_rechazo_caduca_pasado_el_plazo(conn):
    first, _ = _create_story(
        conn, "a", _unit(1.0, 0.0), "Historia A", now=NOW - timedelta(hours=1)
    )
    second, _ = _create_story(
        conn, "b", _unit(0.9, np.sqrt(1 - 0.9**2)), "Historia B", now=NOW
    )
    rejected = FakeAI([{"same": []}])
    assert clusterer.merge_duplicates(conn, rejected, ClusterParams(), NOW) == 0
    assert storage.merge_rejections(conn) == {(first, second)}

    later = NOW + clusterer._MERGE_REJECTION_TTL + timedelta(minutes=1)
    accepted = FakeAI([{"same": [0]}])
    assert clusterer.merge_duplicates(conn, accepted, ClusterParams(), later) == 1
    assert _story_count(conn) == 1


def test_deportes_mismo_tema_pasa_siempre_por_la_ia_para_no_fusionar_partidos():
    params = ClusterParams()
    story = models.StoryRef(
        id=1,
        title="Ceuta - Eibar",
        centroid=_unit(1.0, 0.0),
        updated_at=NOW,
        topic="deportes",
    )
    article = models.Article(
        id=1,
        source_id="uno",
        url="https://uno.example/partido",
        title="Valencia - Espanyol",
        summary=None,
        section=None,
        image=None,
        published_at=None,
        first_seen=NOW,
        last_seen=NOW,
        topic="deportes",
        subtopic="fútbol",
        entities=(),
        kind="deportes",
        scope="espana",
        embedding=_unit(1.0, 0.0),
        story_id=None,
    )

    assert clusterer.decide_for(article, story, 0.99, params) == "doubt"
    system, _user = clusterer.build_same_prompt([])
    assert "partidos distintos" in system
    assert "mismo partido" in system


def test_cronicas_deportivas_con_vector_identico_no_se_unen_sin_ia(conn):
    first = _insert(conn, [("a", _unit(1.0, 0.0), "Ceuta - Eibar, en directo")])[0]
    with conn:
        conn.execute("UPDATE articles SET topic = 'deportes' WHERE id = ?", (first.id,))
    storage.create_story(conn, storage.articles_by_ids(conn, [first.id])[0])
    second = _insert(
        conn,
        [("b", _unit(1.0, 0.0), "Valencia - Espanyol, en directo")],
        now=NOW + timedelta(minutes=1),
    )[0]
    with conn:
        conn.execute("UPDATE articles SET topic = 'deportes' WHERE id = ?", (second.id,))
    fake = FakeAI([{"same": []}, {"same": []}])

    stats = clusterer.cluster_pending(
        conn, fake, ClusterParams(), NOW + timedelta(minutes=1)
    )

    assert fake.calls and fake.calls[0]["kind"] == "cluster"
    assert _story_count(conn) == 2
    assert stats.new_stories == 1
    assert stats.joined == 0


# Criterios de aceptación del agrupado por vecinos (26/12/2026)


def test_criterio1_parecido_a_la_media_pero_a_ningun_miembro_crea_historia_nueva(conn):
    angle = np.radians(80)
    positive = _unit(np.cos(angle), np.sin(angle))
    negative = _unit(np.cos(angle), -np.sin(angle))
    entries = [
        (f"mas{index}", positive, f"Más {index}") for index in range(4)
    ] + [
        (f"menos{index}", negative, f"Menos {index}") for index in range(4)
    ]
    _make_story(conn, entries)
    _insert(conn, [("nuevo", _unit(1.0, 0.0), "Nuevo")], now=NOW + timedelta(minutes=1))

    stats = clusterer.cluster_pending(
        conn, FakeAI(), ClusterParams(), NOW + timedelta(minutes=1)
    )

    assert stats == models.ClusterStats(
        new_stories=1, joined=0, asked_ai=0, merged=0, retired=1
    )
    assert _story_count(conn) == 2


def test_criterio2_casi_identico_a_un_miembro_de_10_no_da_same(conn):
    basis = np.eye(10, dtype=np.float32)
    entries = [("cerca", basis[0], "Cercano")] + [
        (f"lejos{index}", basis[index], f"Lejano {index}")
        for index in range(1, 10)
    ]
    _make_story(conn, entries)
    _insert(conn, [("nuevo", basis[0], "Nuevo")], now=NOW + timedelta(minutes=1))
    fake = FakeAI([{"same": []}])

    stats = clusterer.cluster_pending(
        conn, fake, ClusterParams(), NOW + timedelta(minutes=1)
    )

    assert fake.calls and fake.calls[0]["kind"] == "cluster"
    assert stats == models.ClusterStats(
        new_stories=1, joined=0, asked_ai=1, merged=0, retired=1
    )
    assert _story_count(conn) == 2


def test_criterio3_miembros_de_mas_de_48h_no_cuentan_aunque_historia_activa(conn):
    old = _insert(
        conn,
        [("vieja", _unit(1.0, 0.0), "Vieja")],
        now=NOW - timedelta(hours=49),
    )[0]
    story_id = storage.create_story(conn, old)
    recent = _insert(
        conn,
        [("reciente", _unit(0.0, 1.0), "Reciente")],
        now=NOW - timedelta(hours=1),
    )[0]
    storage.assign_story(conn, recent.id, story_id)
    _insert(conn, [("nueva", _unit(1.0, 0.0), "Nueva")], now=NOW)

    stats = clusterer.cluster_pending(conn, FakeAI(), ClusterParams(), NOW)

    assert stats == models.ClusterStats(
        new_stories=1, joined=0, asked_ai=0, merged=0
    )
    assert _story_count(conn) == 2


def test_criterio4_saco_de_8_se_cierra_no_recibe_mas_ni_se_fusiona(conn):
    u = _unit(1.0, 0.0)
    v = _unit(0.0, 1.0)
    entries = [
        (f"u{index}", u, f"U {index}") for index in range(4)
    ] + [
        (f"v{index}", v, f"V {index}") for index in range(4)
    ]
    story_id, _ = _make_story(conn, entries)
    _insert(conn, [("nuevo", u, "Nuevo")], now=NOW + timedelta(minutes=1))

    stats = clusterer.cluster_pending(
        conn, FakeAI(), ClusterParams(), NOW + timedelta(minutes=1)
    )

    assert stats == models.ClusterStats(
        new_stories=0, joined=1, asked_ai=0, merged=0, retired=1
    )
    row = conn.execute(
        "SELECT closed_at FROM stories WHERE id = ?", (story_id,)
    ).fetchone()
    assert row["closed_at"] is not None
    closed_articles = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE story_id = ?", (story_id,)
    ).fetchone()[0]
    assert closed_articles == 9

    mean = _unit(5.0, 4.0)
    open_story, _ = _make_story(
        conn,
        [(f"media{index}", mean, f"Media {index}") for index in range(8)],
        now=NOW + timedelta(minutes=2),
    )
    merge_ai = FakeAI()
    assert (
        clusterer.merge_duplicates(
            conn, merge_ai, ClusterParams(), NOW + timedelta(minutes=2)
        )
        == 0
    )
    assert merge_ai.calls == []

    storage.close_stories(conn, [open_story], NOW + timedelta(minutes=2))
    _insert(conn, [("tarde", u, "Tarde")], now=NOW + timedelta(minutes=3))
    second = clusterer.cluster_pending(
        conn, FakeAI(), ClusterParams(), NOW + timedelta(minutes=3)
    )
    assert second.new_stories == 1
    assert second.joined == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM articles WHERE story_id = ?", (story_id,)
    ).fetchone()[0] == 9
    late_story = conn.execute(
        "SELECT story_id FROM articles WHERE title = 'Tarde'"
    ).fetchone()["story_id"]
    assert late_story != story_id


def test_criterio4_saco_de_7_no_se_cierra(conn):
    u = _unit(1.0, 0.0)
    v = _unit(0.0, 1.0)
    entries = [
        (f"u{index}", u, f"U {index}") for index in range(4)
    ] + [
        (f"v{index}", v, f"V {index}") for index in range(2)
    ]
    story_id, _ = _make_story(conn, entries)
    _insert(conn, [("nuevo", u, "Nuevo")], now=NOW + timedelta(minutes=1))

    stats = clusterer.cluster_pending(
        conn, FakeAI(), ClusterParams(), NOW + timedelta(minutes=1)
    )

    assert stats == models.ClusterStats(
        new_stories=0, joined=1, asked_ai=0, merged=0
    )
    row = conn.execute(
        "SELECT closed_at FROM stories WHERE id = ?", (story_id,)
    ).fetchone()
    assert row["closed_at"] is None
    assert conn.execute(
        "SELECT COUNT(*) FROM articles WHERE story_id = ?", (story_id,)
    ).fetchone()[0] == 7


def test_criterio5_fusion_que_baja_coherencia_de_0_66_no_se_hace(conn):
    c = 0.74
    angle = np.arccos(c)
    _tilted_story(conn, "a", 0.0)
    _tilted_story(conn, "b", angle)
    fake = FakeAI()

    assert clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW) == 0
    assert fake.calls == []
    assert _story_count(conn) == 2


def test_criterio5_fusion_encadenada_recomprueba_coherencia(conn):
    c = 0.76
    angle = np.arccos(c)
    _tilted_story(conn, "a", -angle)
    _tilted_story(conn, "b", 0.0)
    _tilted_story(conn, "c", angle)
    fake = FakeAI([{"same": [0, 1]}])

    merged = clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW)

    assert merged == 1
    assert len(fake.calls) == 1
    assert _story_count(conn) == 2
    sizes = [
        row["n_articles"]
        for row in conn.execute("SELECT n_articles FROM stories ORDER BY id")
    ]
    assert sizes == [16, 8]


def test_criterio6_dudosos_la_ia_ve_los_3_titulares_mas_parecidos(conn):
    def at(cosine, title, slug):
        sine = np.sqrt(1 - cosine**2)
        return (slug, _unit(cosine, sine), title)

    orthogonal = _unit(0.0, 1.0)
    entries = [
        at(0.80, "Cercano", "cercano"),
        at(0.75, "Medio", "medio"),
        at(0.70, "Tercero", "tercero"),
    ] + [
        (f"lejano{index}", orthogonal, f"Lejano {index}")
        for index in range(5)
    ]
    _make_story(conn, entries)
    _insert(conn, [("nuevo", _unit(1.0, 0.0), "Nuevo")], now=NOW + timedelta(minutes=1))
    fake = FakeAI([{"same": []}])

    clusterer.cluster_pending(
        conn, fake, ClusterParams(), NOW + timedelta(minutes=1)
    )

    assert fake.calls
    assert "Historia (tema: sociedad): Cercano / Medio / Tercero" in (
        fake.calls[0]["user"]
    )
    assert "Lejano" not in fake.calls[0]["user"]


def test_el_ciclo_fusiona_una_historia_recien_creada(conn):
    keep_id, _ = _create_story(conn, "a", _unit(1.0, 0.0), "Historia A")
    _insert(conn, [("b", _unit(0.72, np.sqrt(1 - 0.72**2)), "Historia B")])
    fake = FakeAI([{"same": []}, {"same": [0]}])

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert [call["kind"] for call in fake.calls] == ["cluster", "merge"]
    assert stats.merged == 1
    assert {
        row["story_id"] for row in conn.execute("SELECT story_id FROM articles")
    } == {keep_id}


def test_los_atrasados_de_mas_de_48_h_se_agrupan_entre_si(conn):
    vector = _unit(1.0, 0.0)
    _insert(
        conn,
        [(f"viejo{index}", vector, f"Titular {index}") for index in range(3)],
        now=NOW - timedelta(hours=60),
    )

    clusterer.cluster_pending(conn, FakeAI(), ClusterParams(), NOW)

    assert _story_count(conn) == 1


def _duplicate_pairs(conn, count):
    """Parejas de historias casi iguales, cada pareja en su propio plano."""
    for pair in range(count):
        for side, cosine in (("a", 1.0), ("b", 0.8)):
            vector = np.zeros(2 * count, dtype=np.float32)
            vector[2 * pair] = cosine
            vector[2 * pair + 1] = np.sqrt(1 - cosine**2)
            _create_story(conn, f"{side}{pair}", vector, f"{side} {pair}")


def test_error_de_ia_en_el_segundo_lote_conserva_lo_ya_fusionado(conn):
    _duplicate_pairs(conn, 31)
    fake = FakeAI([{"same": [0]}, AIError("sin servicio")])

    assert clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW) == 1
    assert _story_count(conn) == 61


def test_no_se_preguntan_mas_de_60_pares_de_fusion_por_ciclo(conn):
    _duplicate_pairs(conn, 61)
    fake = FakeAI([{"same": []}, {"same": []}])

    clusterer.merge_duplicates(conn, fake, ClusterParams(), NOW)

    assert len(fake.calls) == 2
    assert len(storage.merge_rejections(conn)) == 60
