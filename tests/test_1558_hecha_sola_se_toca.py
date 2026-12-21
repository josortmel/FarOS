"""#1558 — Pepe, 11-dic 18:12: «rechaze explicitamente tu idea de que son horario protegido que no se pueda
manipular». Los descansos se completan solos (#1547), pero eso solo quiere decir que se marcan hechos al acabar su
hora: una ficha hecha SOLA (hecha_por «faros») se mueve, se cambia y se desmarca como una pendiente.

La regla (acordada con Lienzo, 11-dic):
- movida o cambiada a un rato que todavía no ha acabado, vuelve a «pendiente» (se marcará sola al acabar el nuevo);
- a un rato que ya acabó, sigue hecha sola, con hecha_at = el fin del rato nuevo;
- desmarcada, «pendiente» si su rato no ha acabado y «no_cumplida» si ya acabó (si fuera pendiente, el planificador
  la volvería a marcar hecha en la vuelta siguiente);
- «del día X en adelante» también lleva el cambio a las hechas solas no tocadas desde X, con la misma regla;
- las hechas A MANO siguen siendo historial: ni se cambian ni se desmarcan.
"""

import asyncio
import sqlite3
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from faros import api, db, instancias

LUNES = date(2026, 12, 7)
HOY = date.today()
TOKEN = "t" * 32
H = {"X-FarOS-Token": TOKEN}


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def plantilla(conn, auto=1, hora="12:00", dur=30, owner="alice"):
    cur = conn.execute(
        "INSERT INTO tickets (title, owner, status, source, cadence_days, preferred_time, duration_min, tipo,"
        " dias_semana, autocompleta, created_by, created_at) VALUES ('Descanso', ?, 'accepted', 'recurrente', 1, ?,"
        " ?, 'tarea', '1111111', ?, 'owner', '2026-12-01T09:00:00')",
        (owner, hora, dur, auto),
    )
    conn.commit()
    return cur.lastrowid


def ficha(conn, tid, dia):
    return conn.execute(
        "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha_plantilla = ?", (tid, dia.isoformat())
    ).fetchone()


def a_las(dia, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime(dia.year, dia.month, dia.day, h, m)


def hecha_sola(conn, tid, dia):
    """La ficha de ese día, ya hecha sola (el planificador pasó a las 12:30)."""
    instancias.generar(conn, LUNES)
    instancias.autocompletar(conn, a_las(dia, "12:30"))
    f = ficha(conn, tid, dia)
    assert (f["estado"], f["hecha_por"]) == ("hecha", "faros"), dict(f)
    return f["id"]


# --- el motor ---------------------------------------------------------------------------------------------------


def test_movida_a_una_hora_que_no_ha_pasado_vuelve_a_pendiente_y_se_marca_sola_otra_vez(conn):
    tid = plantilla(conn)
    iid = hecha_sola(conn, tid, LUNES)
    instancias.cambiar_dia(conn, iid, "alice", hoy=LUNES, ahora=a_las(LUNES, "13:00"), hora="17:00")
    f = ficha(conn, tid, LUNES)
    assert (f["estado"], f["hecha_por"], f["hecha_at"], f["hora"], f["tocada"]) == (
        "pendiente",
        None,
        None,
        "17:00",
        1,
    ), dict(f)
    assert instancias.autocompletar(conn, a_las(LUNES, "17:29")) == 0
    assert instancias.autocompletar(conn, a_las(LUNES, "17:30")) == 1
    f = ficha(conn, tid, LUNES)
    assert (f["estado"], f["hecha_por"], f["hecha_at"]) == ("hecha", "faros", "2026-12-07T17:30:00")


def test_movida_a_una_hora_ya_pasada_sigue_hecha_sola_con_el_fin_de_su_rato_nuevo(conn):
    tid = plantilla(conn)
    iid = hecha_sola(conn, tid, LUNES)
    instancias.cambiar_dia(conn, iid, "alice", hoy=LUNES, ahora=a_las(LUNES, "13:00"), hora="10:00", duracion_min=45)
    f = ficha(conn, tid, LUNES)
    assert (f["estado"], f["hecha_por"], f["hecha_at"], f["hora"]) == (
        "hecha",
        "faros",
        "2026-12-07T10:45:00",
        "10:00",
    ), dict(f)


def test_movida_a_otro_dia_que_no_ha_llegado_vuelve_a_pendiente(conn):
    tid = plantilla(conn)
    iid = hecha_sola(conn, tid, LUNES)
    jueves = LUNES + timedelta(days=3)
    instancias.cambiar_dia(conn, iid, "alice", hoy=LUNES, ahora=a_las(LUNES, "13:00"), fecha=jueves)
    f = conn.execute("SELECT * FROM ticket_instances WHERE id = ?", (iid,)).fetchone()
    assert (f["estado"], f["fecha"], f["hecha_por"]) == ("pendiente", jueves.isoformat(), None), dict(f)


def test_desmarcar_una_hecha_sola_cuyo_rato_acabo_la_deja_no_cumplida_y_no_vuelve_a_marcarse(conn):
    tid = plantilla(conn)
    iid = hecha_sola(conn, tid, LUNES)
    instancias.desmarcar(conn, iid, "alice", ahora=a_las(LUNES, "13:00"))
    f = ficha(conn, tid, LUNES)
    assert (f["estado"], f["hecha_por"], f["hecha_at"]) == ("no_cumplida", None, None), dict(f)
    assert instancias.autocompletar(conn, a_las(LUNES, "13:05")) == 0
    assert ficha(conn, tid, LUNES)["estado"] == "no_cumplida"
    # y después se puede marcar a mano, como cualquier no cumplida
    instancias.completar(conn, iid, "alice", ahora="2026-12-07T19:00:00")
    f = ficha(conn, tid, LUNES)
    assert (f["estado"], f["hecha_por"]) == ("hecha", "alice")


def test_desmarcar_una_hecha_sola_antes_de_que_acabe_su_rato_la_deja_pendiente(conn):
    tid = plantilla(conn)
    iid = hecha_sola(conn, tid, LUNES)
    instancias.desmarcar(conn, iid, "alice", ahora=a_las(LUNES, "12:10"))
    assert ficha(conn, tid, LUNES)["estado"] == "pendiente"


def test_una_hecha_a_mano_sigue_siendo_historial(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    iid = ficha(conn, tid, LUNES)["id"]
    instancias.completar(conn, iid, "alice", ahora="2026-12-07T12:05:00")
    with pytest.raises(instancias.FichaError):
        instancias.cambiar_dia(conn, iid, "alice", hoy=LUNES, ahora=a_las(LUNES, "13:00"), hora="17:00")
    with pytest.raises(instancias.FichaError):
        instancias.desmarcar(conn, iid, "alice", ahora=a_las(LUNES, "13:00"))
    f = ficha(conn, tid, LUNES)
    assert (f["estado"], f["hecha_por"], f["hora"]) == ("hecha", "alice", "12:00")


def test_desmarcar_solo_vale_para_una_hecha(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    with pytest.raises(instancias.FichaError):
        instancias.desmarcar(conn, ficha(conn, tid, LUNES)["id"], "alice", ahora=a_las(LUNES, "13:00"))


def test_del_dia_x_en_adelante_lleva_el_cambio_tambien_a_la_hecha_sola_de_ese_dia(conn):
    tid = plantilla(conn)
    iid = hecha_sola(conn, tid, LUNES)
    cuenta = instancias.aplicar_plantilla(
        conn, tid, {"preferred_time": "17:00"}, LUNES, "alice", ahora=a_las(LUNES, "13:00")
    )
    assert iid in {c["id"] for c in cuenta["cambian"]}, cuenta
    f = ficha(conn, tid, LUNES)
    assert (f["hora"], f["estado"], f["hecha_por"]) == ("17:00", "pendiente", None), dict(f)
    assert ficha(conn, tid, LUNES + timedelta(days=1))["hora"] == "17:00"
    # en seco la cuenta ya la incluye
    seco = instancias.aplicar_plantilla(
        conn, tid, {"preferred_time": "18:00"}, LUNES, "alice", dry_run=True, ahora=a_las(LUNES, "13:00")
    )
    assert iid in {c["id"] for c in seco["cambian"]}


def test_del_dia_x_en_adelante_deja_quieta_la_hecha_a_mano(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    iid = ficha(conn, tid, LUNES)["id"]
    instancias.completar(conn, iid, "alice", ahora="2026-12-07T12:05:00")
    cuenta = instancias.aplicar_plantilla(
        conn, tid, {"preferred_time": "17:00"}, LUNES, "alice", ahora=a_las(LUNES, "13:00")
    )
    assert iid in {c["id"] for c in cuenta["se_quedan"]}
    assert ficha(conn, tid, LUNES)["hora"] == "12:00"


# --- la API y el MCP --------------------------------------------------------------------------------------------


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "load_token", lambda: TOKEN)
    db.connect(tmp_path / "t.db").close()
    c = sqlite3.connect(str(tmp_path / "t.db"), check_same_thread=False)
    c.row_factory = sqlite3.Row
    yield TestClient(api.create_app(c)), c
    c.close()


def test_api_mueve_y_desmarca_una_hecha_sola_y_no_una_hecha_a_mano(cli):
    cl, c = cli
    tid = plantilla(c)
    instancias.generar(c, LUNES)
    martes, miercoles, jueves = (LUNES + timedelta(days=k) for k in (1, 2, 3))
    instancias.autocompletar(c, a_las(martes, "12:30"))  # lunes y martes, hechas solas
    lun, mar = ficha(c, tid, LUNES)["id"], ficha(c, tid, martes)["id"]
    r = cl.patch(
        f"/api/fichas/{lun}", headers=H, json={"agent": "alice", "fecha": (HOY + timedelta(days=1)).isoformat()}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["estado"], r.json()["hecha_por"], r.json()["hecha_at"]) == ("pendiente", None, None)
    r = cl.post(f"/api/fichas/{mar}/desmarcar", headers=H, json={"agent": "alice"})
    assert r.status_code == 200, r.text
    assert (r.json()["estado"], r.json()["hecha_por"], r.json()["hecha_at"]) == ("no_cumplida", None, None)
    a_mano = ficha(c, tid, jueves)["id"]
    instancias.completar(c, a_mano, "alice")
    assert cl.patch(f"/api/fichas/{a_mano}", headers=H, json={"agent": "alice", "hora": "17:00"}).status_code == 400
    assert cl.post(f"/api/fichas/{a_mano}/desmarcar", headers=H, json={"agent": "alice"}).status_code == 400
    assert ficha(c, tid, miercoles)["estado"] == "pendiente"


def test_mcp_desmarcar_ficha_es_un_cliente_fino(monkeypatch):
    from faros import mcp_server

    hechas = []
    monkeypatch.setattr(mcp_server, "_call", lambda m, p, **kw: hechas.append((m, p, kw)) or {"ok": True})
    asyncio.run(mcp_server.mcp.call_tool("desmarcar_ficha", {"agent": "alice", "instance_id": 7}))
    assert hechas[-1] == ("POST", "/api/fichas/7/desmarcar", {"json": {"agent": "alice"}})
