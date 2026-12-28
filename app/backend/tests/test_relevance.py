"""Pruebas de la puntuación de importancia con IA, sin red."""

import re
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import models, relevance, storage
from laredaccion.ai_client import AIError
from laredaccion.config import Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

_SYSTEM = (
    "Puntúas la trascendencia pública de noticias para la portada de un "
    "diario generalista español. Para cada titular, una nota entera de 0 a "
    "10 según el hecho, no según lo llamativo del titular:\n"
    "9-10 cambia la vida política, económica o social del país o del mundo; "
    "7-8 consecuencias serias para mucha gente, decisiones de gobiernos, "
    "parlamentos o altos tribunales, catástrofes; "
    "5-6 relevante a escala nacional; 3-4 interés de sección, alcance local "
    "o sectorial; 1-2 anécdota, suceso menor, famoseo, fichaje, curiosidad; "
    "0 servicio, tiempo por ciudades, horóscopo, sorteos, consejos o "
    "publicidad.\n"
    "Usa toda la escala; no premies ni castigues a ningún partido. Responde "
    'solo JSON: {"notas": {"<id>": nota, ...}} con todos los ids.'
)


def _source(source_id="uno", category="general"):
    return models.SourceDef(
        id=source_id,
        name=source_id.title(),
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _item(source_id, key, title, position):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{key}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=position,
        heading_level=None,
    )


def _enrich(article_id):
    return models.Enrichment(
        article_id=article_id,
        topic="sociedad",
        subtopic=None,
        entities=(),
        kind="noticia",
        scope="espana",
        embedding=np.array([1.0, 0.0], dtype=np.float32),
    )


def _conn(tmp_path, sources=("uno",)):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    storage.sync_sources(conn, [_source(source) for source in sources])
    return conn


def _fetch(conn, source_id, key, title, seen, position=0):
    ids = storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(_item(source_id, key, title, position),),
        ),
        seen,
    )
    storage.save_enrichment(conn, [_enrich(ids[0])])
    return ids[0]


def _story(conn, source_id, key, title, seen, position=0):
    article_id = _fetch(
        conn, source_id, key, title, seen, position=position
    )
    article = storage.articles_by_ids(conn, [article_id])[0]
    return storage.create_story(conn, article)


def _add_article(conn, story_id, source_id, key, title, seen, position=0):
    article_id = _fetch(
        conn, source_id, key, title, seen, position=position
    )
    storage.assign_story(conn, article_id, story_id)
    return article_id


class FakeAI:
    """IA simulada que responde notas por índice del lote."""

    def __init__(self, notes=None, fail=False):
        self.notes = notes
        self.fail = fail
        self.ready = True
        self.calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.calls.append({"kind": kind, "system": system, "user": user})
        if self.fail:
            raise AIError("IA caída")
        if self.notes is not None:
            return self.notes
        indexes = [
            int(match.group(1))
            for match in re.finditer(r"(?m)^(\d+):", user)
        ]
        return {"notas": {str(index): 5 for index in indexes}}


def test_score_pending_guarda_notas_y_prompt(tmp_path):
    conn = _conn(tmp_path)
    try:
        story_id = _story(
            conn, "uno", "a", "Titular de prueba", NOW, position=0
        )
        ai = FakeAI({"notas": {"0": 8}})

        saved = relevance.score_pending(
            conn, ai, Settings(), NOW
        )

        assert saved == 1
        assert len(ai.calls) == 1
        call = ai.calls[0]
        assert call["kind"] == "relevancia"
        assert call["system"] == _SYSTEM
        assert call["user"] == "0: Titular de prueba"
        row = conn.execute(
            "SELECT relevance, relevance_at FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
        assert row["relevance"] == 8.0
        assert row["relevance_at"] == NOW.isoformat()
        bundle = storage.story_detail(conn, story_id)
        assert bundle.relevance == 8.0
        assert bundle.relevance_at == NOW
    finally:
        conn.close()


def test_score_pending_sin_ia_o_sin_ready_no_llama(tmp_path):
    conn = _conn(tmp_path)
    try:
        _story(conn, "uno", "a", "Titular", NOW)
        ai = FakeAI()
        ai.ready = False

        assert relevance.score_pending(conn, None, Settings(), NOW) == 0
        assert relevance.score_pending(conn, ai, Settings(), NOW) == 0
        assert ai.calls == []
    finally:
        conn.close()


def test_score_pending_no_repite_y_repite_a_las_6h_solo_si_hay_nuevo_articulo(
    tmp_path,
):
    conn = _conn(tmp_path, ("uno", "dos"))
    try:
        story_id = _story(
            conn, "uno", "vieja", "Vieja", NOW - timedelta(hours=8)
        )
        storage.save_relevance(
            conn, {story_id: 7}, NOW - timedelta(hours=7)
        )
        ai = FakeAI()

        assert relevance.score_pending(conn, ai, Settings(), NOW) == 0
        assert ai.calls == []

        _add_article(
            conn, story_id, "dos", "nueva", "Nueva", NOW
        )
        assert relevance.score_pending(conn, ai, Settings(), NOW) == 1
        assert len(ai.calls) == 1
        assert ai.calls[0]["user"] == "0: Nueva"

        # Con la nota recién guardada no se repite.
        assert relevance.score_pending(conn, ai, Settings(), NOW) == 0
        assert len(ai.calls) == 1

        # Nota de hace 5 h con artículo nuevo: aún no toca repetir.
        old_story = _story(
            conn,
            "uno",
            "otra",
            "Otra",
            NOW - timedelta(hours=6),
        )
        storage.save_relevance(
            conn, {old_story: 4}, NOW - timedelta(hours=5)
        )
        _add_article(
            conn, old_story, "dos", "otra-nueva", "Otra nueva", NOW
        )
        assert relevance.score_pending(conn, ai, Settings(), NOW) == 0
        assert len(ai.calls) == 1
    finally:
        conn.close()


def test_score_pending_ignora_notas_invalidas_y_aguanta_aierror(
    tmp_path, caplog
):
    conn = _conn(tmp_path, ("uno", "dos"))
    try:
        valid_id = _story(conn, "uno", "valida", "Titular válido", NOW)
        invalid_id = _story(
            conn, "dos", "invalida", "Titular inválido", NOW
        )

        class ByTitleAI(FakeAI):
            def chat_json(self, kind, system, user, max_tokens=8000):
                self.calls.append(
                    {"kind": kind, "system": system, "user": user}
                )
                notes = {}
                for line in user.splitlines():
                    index, title = line.split(": ", 1)
                    notes[index] = (
                        7 if title == "Titular válido" else True
                    )
                return {"notas": notes}

        ai = ByTitleAI()
        assert relevance.score_pending(conn, ai, Settings(), NOW) == 1
        rows = {
            row["id"]: row["relevance"]
            for row in conn.execute(
                "SELECT id, relevance FROM stories WHERE id IN (?, ?)",
                (valid_id, invalid_id),
            )
        }
        assert rows[valid_id] == 7.0
        assert rows[invalid_id] is None

        # También ignora fuera de rango y cadenas.
        for bad in (11, -1, "5", False, None):
            story_id = _story(
                conn,
                "uno",
                f"mala-{bad}",
                "Mala",
                NOW,
            )
            failing = FakeAI({"notas": {"0": bad}})
            assert (
                relevance.score_pending(conn, failing, Settings(), NOW)
                == 0
            )
            row = conn.execute(
                "SELECT relevance FROM stories WHERE id = ?", (story_id,)
            ).fetchone()
            assert row["relevance"] is None

        caplog.clear()
        pending_id = _story(conn, "uno", "error", "Error", NOW)
        ai_error = FakeAI(fail=True)
        assert relevance.score_pending(
            conn, ai_error, Settings(), NOW
        ) == 0
        row = conn.execute(
            "SELECT relevance FROM stories WHERE id = ?", (pending_id,)
        ).fetchone()
        assert row["relevance"] is None
        assert "Relevancia" in caplog.text
    finally:
        conn.close()


def test_score_pending_titular_mejor_colocado_y_150_caracteres(tmp_path):
    conn = _conn(tmp_path, ("uno", "dos"))
    try:
        story_id = _story(
            conn,
            "uno",
            "mejor",
            "Titular largo " + "x" * 200,
            NOW - timedelta(hours=2),
            position=0,
        )
        _add_article(
            conn,
            story_id,
            "dos",
            "reciente",
            "Titular reciente mejor situado?",
            NOW - timedelta(hours=1),
            position=2,
        )
        ai = FakeAI()

        assert relevance.score_pending(conn, ai, Settings(), NOW) == 1

        line = ai.calls[0]["user"]
        assert line.startswith("0: Titular largo ")
        assert len(line) == len("0: ") + 150
    finally:
        conn.close()


def test_score_pending_sin_puesto_usa_el_mas_reciente(tmp_path):
    conn = _conn(tmp_path, ("uno", "dos"))
    try:
        story_id = _story(
            conn,
            "uno",
            "antiguo",
            "Antiguo",
            NOW - timedelta(hours=2),
            position=None,
        )
        _add_article(
            conn,
            story_id,
            "dos",
            "nuevo",
            "Más reciente",
            NOW - timedelta(hours=1),
            position=None,
        )
        ai = FakeAI()

        assert relevance.score_pending(conn, ai, Settings(), NOW) == 1
        assert ai.calls[0]["user"] == "0: Más reciente"
    finally:
        conn.close()


def test_score_pending_lotes_de_40_indices_desde_cero(tmp_path):
    conn = _conn(tmp_path)
    try:
        ids = storage.record_fetch(
            conn,
            "uno",
            models.FetchOutcome(
                ok=True,
                error=None,
                items=tuple(
                    _item("uno", f"t{index}", f"Titular {index}", index)
                    for index in range(41)
                ),
            ),
            NOW,
        )
        storage.save_enrichment(conn, [_enrich(article_id) for article_id in ids])
        articles = storage.articles_by_ids(conn, ids)
        for article in articles:
            storage.create_story(conn, article)
        ai = FakeAI()

        saved = relevance.score_pending(conn, ai, Settings(), NOW)

        assert saved == 41
        assert len(ai.calls) == 2
        first = ai.calls[0]["user"].splitlines()
        second = ai.calls[1]["user"].splitlines()
        assert len(first) == 40
        assert len(second) == 1
        assert first[0].startswith("0: ")
        assert first[39].startswith("39: ")
        assert second[0].startswith("0: ")
        assert all(re.match(r"^\d+: ", line) for line in first + second)
    finally:
        conn.close()


def test_score_pending_prioriza_las_que_no_tienen_nota(tmp_path):
    conn = _conn(tmp_path, ("uno", "dos"))
    try:
        with_note = _story(
            conn,
            "uno",
            "con-nota",
            "Con nota",
            NOW - timedelta(hours=8),
            position=0,
        )
        storage.save_relevance(
            conn, {with_note: 9}, NOW - timedelta(hours=7)
        )
        _add_article(
            conn, with_note, "dos", "con-nota-2", "Con nota 2", NOW
        )
        without_note = _story(
            conn, "uno", "sin-nota", "Sin nota", NOW, position=5
        )
        assert without_note != with_note
        ai = FakeAI()

        assert relevance.score_pending(conn, ai, Settings(), NOW) == 2

        lines = ai.calls[0]["user"].splitlines()
        assert "Sin nota" in lines[0]
        assert any("Con nota" in line for line in lines[1:])
    finally:
        conn.close()


def test_score_pending_no_pasa_de_200_por_ciclo(monkeypatch):
    items = [
        models.RankedStory(
            bundle=models.StoryBundle(
                id=index, title="T", first_seen=NOW, updated_at=NOW,
                articles=(), appearances=(), source_names={},
            ),
            score=0.0,
            explanation=(),
        )
        for index in range(201)
    ]
    monkeypatch.setattr(
        relevance.ranker, "build_feed", lambda *_args: items
    )
    assert len(relevance._candidates(None, Settings(), NOW)) == 200


def _feed_item(story_id, *, first_seen=NOW, relevance=None):
    return models.RankedStory(
        bundle=models.StoryBundle(
            id=story_id,
            title=f"Titular {story_id}",
            first_seen=first_seen,
            updated_at=first_seen,
            articles=(),
            appearances=(),
            source_names={},
            relevance=relevance,
        ),
        score=0.0,
        explanation=(),
    )


def test_score_pending_rellena_hasta_200_con_general_fuera_de_las_120(
    monkeypatch,
):
    views = [_feed_item(index) for index in range(1, 121)]
    extra = [_feed_item(index) for index in range(121, 221)]
    old = _feed_item(900, first_seen=NOW - timedelta(hours=25))
    with_note = _feed_item(901, relevance=7)
    calls = []

    def fake_build_feed(conn, settings, view, now, limit, offset):
        calls.append((view, limit))
        if view == "general" and limit == 120:
            return views
        if view == "general" and limit == 2000:
            return [*extra, old, with_note, views[0]]
        return []

    monkeypatch.setattr(relevance.ranker, "build_feed", fake_build_feed)

    candidates = relevance._candidates(None, Settings(), NOW)

    ids = [item.bundle.id for item in candidates]
    assert len(ids) == 200
    assert len(set(ids)) == 200
    assert ids[:120] == list(range(1, 121))
    assert ids[120:] == list(range(121, 201))
    assert 900 not in ids and 901 not in ids
    assert calls == [
        ("general", 120),
        ("nacional", 120),
        ("internacional", 120),
        ("general", 2000),
    ]


def test_score_pending_puntua_una_historia_de_un_medio_fuera_de_las_120(
    tmp_path, monkeypatch
):
    conn = _conn(tmp_path)
    try:
        story_id = _story(
            conn, "uno", "extra", "Titular extra", NOW
        )
        bundle = storage.story_detail(conn, story_id)
        item = models.RankedStory(
            bundle=bundle, score=0.0, explanation=()
        )

        def fake_build_feed(conn, settings, view, now, limit, offset):
            if view == "general" and limit == 2000:
                return [item]
            return []

        monkeypatch.setattr(relevance.ranker, "build_feed", fake_build_feed)
        ai = FakeAI()

        saved = relevance.score_pending(conn, ai, Settings(), NOW)

        assert saved == 1
        assert ai.calls[0]["user"] == "0: Titular extra"
        row = conn.execute(
            "SELECT relevance FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
        assert row["relevance"] == 5.0
    finally:
        conn.close()
