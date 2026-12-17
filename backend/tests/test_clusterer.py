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


def test_decide_usa_los_umbrales_por_defecto():
    params = ClusterParams()

    assert clusterer.decide(0.85, params) == "same"
    assert clusterer.decide(0.70, params) == "doubt"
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


def test_el_centroide_se_actualiza_tras_unir_un_articulo(conn):
    # El tercero (46.2°) queda por debajo de same frente al primero (coseno
    # 0.692) pero por encima frente al centroide actualizado (15°: 0.855).
    _insert(
        conn,
        [
            ("uno", _unit(np.cos(np.radians(0)), np.sin(np.radians(0))), "Uno"),
            ("dos", _unit(np.cos(np.radians(30)), np.sin(np.radians(30))), "Dos"),
            ("tres", _unit(np.cos(np.radians(46.2)), np.sin(np.radians(46.2))), "Tres"),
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
    fake = FakeAI([{"same": list(range(30))}, {"same": []}])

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


def _create_story(conn, slug, vector, title, now=NOW):
    article = _insert(conn, [(slug, vector, title)], now=now)[0]
    return storage.create_story(conn, article), article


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

    stats = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert stats == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=1, merged=1
    )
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

    first = clusterer.cluster_pending(conn, fake, ClusterParams(), NOW)

    assert first == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=1, merged=0
    )
    assert _story_count(conn) == 2
    assert storage.merge_rejections(conn) == {(keep_id, drop_id)}

    second = clusterer.cluster_pending(conn, FakeAI(), ClusterParams(), NOW)

    assert second == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=0, merged=0
    )


def test_merge_duplicates_no_pregunta_por_debajo_del_umbral(conn):
    _create_story(conn, "a", _unit(1.0, 0.0), "Historia A")
    _create_story(
        conn, "b", _unit(0.6, np.sqrt(1 - 0.6**2)), "Historia B"
    )
    fake = FakeAI()

    assert ClusterParams().merge_threshold == 0.66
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


def test_story_headlines_da_titulares_distintos_en_orden_y_con_tope(conn):
    story_id, _ = _create_story(conn, "a", _unit(1.0, 0.0), "Primero")
    later = _insert(
        conn,
        [
            ("b", _unit(1.0, 0.0), "Primero"),
            ("c", _unit(1.0, 0.0), "Segundo"),
            ("d", _unit(1.0, 0.0), "Tercero"),
            ("e", _unit(1.0, 0.0), "Cuarto"),
        ],
        now=NOW + timedelta(minutes=5),
    )
    for article in later:
        storage.assign_story(conn, article.id, story_id)

    assert storage.story_headlines(conn, [story_id], 3) == {
        story_id: ["Primero", "Segundo", "Tercero"]
    }
    assert storage.story_headlines(conn, [], 3) == {}
    assert storage.story_headlines(conn, [story_id], 0) == {}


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

def test_merge_duplicates_umbral_mas_bajo_pregunta_a_0_665(conn):
    keep_id, _ = _create_story(conn, "a", _unit(1.0, 0.0), "Historia A")
    drop_id, _ = _create_story(
        conn, "b", _unit(0.665, np.sqrt(1 - 0.665**2)), "Historia B"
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

    stats = clusterer.cluster_pending(
        conn, accepted, ClusterParams(), later
    )

    assert stats == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=1, merged=1
    )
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
    first_stats = clusterer.cluster_pending(
        conn, again, ClusterParams(), later
    )
    assert first_stats.asked_ai == 1
    assert storage.merge_rejection_times(conn)[(first, second)] == later

    untouched = FakeAI()
    second_stats = clusterer.cluster_pending(
        conn, untouched, ClusterParams(), later + timedelta(minutes=1)
    )
    assert second_stats == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=0, merged=0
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


def test_merge_duplicates_en_ciclo_ignora_historias_no_actualizadas(conn):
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

    stats = clusterer.cluster_pending(
        conn, untouched, ClusterParams(), later
    )
    assert stats == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=0, merged=0
    )
    assert untouched.calls == []
    assert storage.merge_rejection_times(conn)[(first, second)] == NOW

