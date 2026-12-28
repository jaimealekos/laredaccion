"""Pruebas del filtro de hechos de «Lo que casi nadie cuenta»."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from laredaccion import facts, outlook, storage
from laredaccion.ai_client import AIError
from laredaccion.config import Settings

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)


class _FakeAI:
    ready = True

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def chat_json(self, kind, system, user):
        self.calls.append((kind, user))
        if isinstance(self.answer, Exception):
            raise self.answer
        if callable(self.answer):
            return self.answer(len(self.calls))
        return self.answer


@pytest.fixture
def conn(tmp_path, monkeypatch):
    conn = storage.connect(tmp_path / "hechos.sqlite")
    with conn:
        for story_id in (1, 2, 3):
            conn.execute(
                "INSERT INTO stories (id, title, centroid, n_articles, "
                "first_seen, updated_at) VALUES (?, ?, ?, 1, ?, ?)",
                (
                    story_id,
                    f"Titular {story_id}",
                    b"",
                    NOW.isoformat(),
                    NOW.isoformat(),
                ),
            )
    items = [
        SimpleNamespace(
            bundle=SimpleNamespace(
                id=story_id, title=f"Titular {story_id}", articles=()
            )
        )
        for story_id in (1, 2, 3)
    ]
    monkeypatch.setattr(outlook, "candidates", lambda *args: items)
    yield conn
    conn.close()


def test_guarda_marcadas_y_no_marcadas_y_no_las_repite(conn):
    ai = _FakeAI({"hechos": [0, "2", 99]})
    assert facts.check_pending(conn, ai, Settings(), NOW) == 3
    assert storage.fact_marks(conn, [1, 2, 3]) == {
        1: True,
        2: False,
        3: True,
    }
    assert facts.check_pending(conn, ai, Settings(), NOW) == 0
    assert len(ai.calls) == 2
    assert ai.calls[0][0] == "hechos"
    assert "1: Titular 2" in ai.calls[0][1]


@pytest.mark.parametrize(
    "answer", [AIError("caída"), {}, {"hechos": "0"}, []]
)
def test_un_fallo_de_la_ia_no_marca_nada(conn, answer):
    assert facts.check_pending(conn, _FakeAI(answer), Settings(), NOW) == 0
    assert storage.fact_marks(conn, [1, 2, 3]) == {}


def test_solo_vale_lo_marcado_en_las_dos_pasadas(conn):
    ai = _FakeAI(lambda call: {"hechos": [0, 1] if call == 1 else [1, 2]})
    assert facts.check_pending(conn, ai, Settings(), NOW) == 3
    assert storage.fact_marks(conn, [1, 2, 3]) == {
        1: False,
        2: True,
        3: False,
    }


def test_sin_ia_no_hace_nada(conn):
    assert facts.check_pending(conn, None, Settings(), NOW) == 0
