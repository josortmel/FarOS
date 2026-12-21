"""#1435 — una edición del título, la descripción o el criterio guarda el valor de antes (post-mortem del
27-nov: al apuntar un sí de Pepe se pisó entera la descripción de Prima en #1402, y ticket_history solo
decía «editado: description»; se recuperó de la copia diaria de la base, que podía no haber existido).
Y update_ticket admite append_description, que añade al final en vez de sustituir."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from faros import api, db
from faros import service as s

TOKEN = "t" * 32
H = {"X-FarOS-Token": TOKEN}


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def _nueva(conn, descripcion="la original de Prima"):
    return s.propose_ticket(conn, "alice", "una tarea", description=descripcion, owner="alice")["ticket"]["id"]


def _ediciones(conn, tid):
    return [(e["field"], e["antes"], e["despues"], e["changed_by"]) for e in s.ticket_history(conn, tid)["edits"]]


def test_dos_ediciones_de_la_descripcion_dejan_los_tres_valores(conn):
    tid = _nueva(conn)
    s.update_ticket(conn, "bob", tid, description="la primera edición")
    s.update_ticket(conn, "carol", tid, description="la segunda edición")
    assert _ediciones(conn, tid) == [
        ("description", "la original de Prima", "la primera edición", "bob"),
        ("description", "la primera edición", "la segunda edición", "carol"),
    ]


def test_titulo_y_criterio_tambien_y_lo_demas_no(conn):
    tid = _nueva(conn)
    s.update_ticket(conn, "bob", tid, title="otro título", verify_criteria="C1: algo [salida]", priority="alta")
    assert sorted(_ediciones(conn, tid)) == [
        ("title", "una tarea", "otro título", "bob"),
        ("verify_criteria", None, "C1: algo [salida]", "bob"),
    ]


def test_guardar_el_mismo_texto_no_deja_edicion(conn):
    tid = _nueva(conn)
    s.update_ticket(conn, "bob", tid, description="la original de Prima")
    assert _ediciones(conn, tid) == []


def test_append_description_anade_al_final_y_guarda_la_vieja(conn):
    tid = _nueva(conn)
    t = s.update_ticket(conn, "bob", tid, append_description="Pepe dijo que sí (2-dic).")
    assert t["description"] == "la original de Prima\nPepe dijo que sí (2-dic)."
    assert _ediciones(conn, tid) == [
        ("description", "la original de Prima", "la original de Prima\nPepe dijo que sí (2-dic).", "bob"),
    ]


def test_append_description_sobre_una_vacia_no_deja_salto_delante(conn):
    tid = _nueva(conn, descripcion="")
    assert s.update_ticket(conn, "bob", tid, append_description="la primera línea")["description"] == "la primera línea"


def test_description_y_append_description_a_la_vez_se_rechaza(conn):
    tid = _nueva(conn)
    with pytest.raises(s.TicketError) as e:
        s.update_ticket(conn, "bob", tid, description="x", append_description="y")
    assert e.value.field == "append_description"
    assert s.ticket_history(conn, tid)["ticket"]["description"] == "la original de Prima"


def test_append_description_vacio_se_rechaza(conn):
    tid = _nueva(conn)
    with pytest.raises(s.TicketError) as e:
        s.update_ticket(conn, "bob", tid, append_description="   ")
    assert e.value.field == "append_description" and e.value.code == "ticket.append_empty"


def test_esquema_20_crea_la_tabla():
    c = db.connect(":memory:")
    assert db.SCHEMA_VERSION >= 20  # la tabla existe desde la v20 (#1505 subió a la v21)
    assert c.execute("SELECT 1 FROM sqlite_master WHERE name='ticket_edits'").fetchone()
    c.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "load_token", lambda: TOKEN)
    db.connect(tmp_path / "t.db").close()
    c = sqlite3.connect(str(tmp_path / "t.db"), check_same_thread=False)
    c.row_factory = sqlite3.Row
    yield TestClient(api.create_app(c)), c
    c.close()


def test_api_append_y_el_historial_devuelve_el_valor_de_antes(client):
    cli, c = client
    tid = _nueva(c)
    r = cli.patch(f"/api/tickets/{tid}", headers=H, json={"agent": "bob", "append_description": "añadido"})
    assert r.status_code == 200 and r.json()["description"] == "la original de Prima\nañadido"
    h = cli.get(f"/api/tickets/{tid}/history", headers=H).json()
    assert [(e["field"], e["antes"]) for e in h["edits"]] == [("description", "la original de Prima")]
