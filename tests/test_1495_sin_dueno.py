"""#1495: una tarea creada sin dueño no salía en el calendario (owner = null no cae en ningún carril).

Lo vio Pepe el 4-dic con #1494 «Corte de pelo» (la arregló Eco a mano). En la base de la casa, el 9-dic: 21 tareas sin
dueño; las 20 de agentes, rechazadas o caducadas; la única viva, otra de Pepe (#1308, 17-nov), que tampoco salió nunca
en su calendario.

El dueño NO se pone solo: «sin dueño» es una tarea de quien la coja (el claim implícito: el dueño pasa a ser quien la
empieza, test_claim_implicito_ownerless) y las agénticas se las queda runner-bot al correr. Lo que falla es el
calendario: una tarea sin dueño se pinta en el carril de QUIEN LA CREÓ, marcada «sin_dueno».
"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from faros import agenda, api, db
from faros import service as s

TOKEN = "t" * 32
H = {"X-FarOS-Token": TOKEN}


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "load_token", lambda: TOKEN)
    db.connect(tmp_path / "t.db").close()
    c = sqlite3.connect(str(tmp_path / "t.db"), check_same_thread=False)
    c.row_factory = sqlite3.Row
    yield TestClient(api.create_app(c)), c
    c.close()


def test_la_tarea_sin_dueno_creada_desde_la_app_sale_en_el_carril_de_quien_la_crea(cli):
    cl, c = cli
    r = cl.post(
        "/api/tickets",
        headers=H,
        json={"agent": "owner", "title": "Corte de pelo", "scheduled_at": "2026-12-09T11:15", "auto_accept": True},
    )
    assert r.status_code == 200, r.text
    t = r.json()["ticket"]
    assert t["owner"] is None  # sigue siendo de quien la coja
    todos = agenda.occurrences(c, "2026-12-09", "2026-12-09")["items"]
    suyos = agenda.occurrences(c, "2026-12-09", "2026-12-09", agent="owner")["items"]
    for items in (todos, suyos):
        (it,) = [i for i in items if i["ticket_id"] == t["id"]]
        assert it["owner"] == "owner" and it["sin_dueno"] is True
    assert [i for i in agenda.occurrences(c, "2026-12-09", "2026-12-09", agent="alice")["items"]] == []


def test_con_dueno_no_cambia_nada():
    conn = db.connect(":memory:")
    t = s.propose_ticket(conn, "owner", "Para Alice", owner="alice", scheduled_at="2026-12-09T10:00", auto_accept=True)
    (it,) = agenda.occurrences(conn, "2026-12-09", "2026-12-09")["items"]
    assert it["ticket_id"] == t["ticket"]["id"] and it["owner"] == "alice" and not it.get("sin_dueno")


def test_quien_la_empieza_se_la_queda_y_sale_en_su_carril():
    conn = db.connect(":memory:")
    t = s.propose_ticket(conn, "owner", "De la bolsa", scheduled_at="2026-12-09T10:00", auto_accept=True)["ticket"]
    s.start_ticket(conn, "bob", t["id"])
    (it,) = agenda.occurrences(conn, "2026-12-09", "2026-12-09")["items"]
    assert it["owner"] == "bob" and not it.get("sin_dueno")
