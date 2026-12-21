"""#1547 — Pepe, 10-dic 17:05: los descansos y ratos libres no pasan a franja; siguen siendo tareas, y hay un tipo
nuevo de tarea que se completa sola cuando acaba su hora, sin verificación.

En la base es tickets.autocompleta = 1 en una tarea que se repite (sin reconstruir la tabla para tocar el CHECK de
tipo). Una ficha pendiente de una plantilla así pasa a HECHA cuando acaba su rato (fecha + hora + duración; sin hora,
al final del día), con hecha_por «faros» y hecha_at = la hora en que acabó. No sale nunca como no cumplida.
"""

from datetime import date, datetime, timedelta

import pytest

from faros import db, instancias
from faros import service as s

LUNES = date(2026, 12, 7)


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def plantilla(conn, auto=1, hora="12:00", dur=30, owner="alice"):
    cur = conn.execute(
        "INSERT INTO tickets (title, owner, status, source, cadence_days, preferred_time, duration_min, tipo,"
        " dias_semana, autocompleta, created_by, created_at) VALUES ('Descanso', ?, 'accepted', 'recurrente', 1, ?,"
        " ?, 'tarea', '1111100', ?, 'owner', '2026-12-01T09:00:00')",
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


def test_se_completa_sola_al_acabar_su_rato_y_no_antes(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    assert instancias.autocompletar(conn, a_las(LUNES, "12:29")) == 0
    assert ficha(conn, tid, LUNES)["estado"] == "pendiente"
    assert instancias.autocompletar(conn, a_las(LUNES, "12:30")) == 1
    f = ficha(conn, tid, LUNES)
    assert f["estado"] == "hecha" and f["hecha_por"] == "faros" and f["hecha_at"] == "2026-12-07T12:30:00", dict(f)
    assert ficha(conn, tid, LUNES + timedelta(days=1))["estado"] == "pendiente"  # la de mañana, no


def test_una_tarea_normal_no_se_completa_sola(conn):
    tid = plantilla(conn, auto=0)
    instancias.generar(conn, LUNES)
    assert instancias.autocompletar(conn, a_las(LUNES, "23:00")) == 0
    assert ficha(conn, tid, LUNES)["estado"] == "pendiente"


def test_una_anulada_no_y_una_movida_a_su_hora_nueva(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    martes = LUNES + timedelta(days=1)
    instancias.anular(conn, ficha(conn, tid, LUNES)["id"], "alice")
    instancias.cambiar_dia(conn, ficha(conn, tid, martes)["id"], "alice", hoy=LUNES, hora="18:00")
    instancias.autocompletar(conn, a_las(martes, "17:00"))
    assert ficha(conn, tid, LUNES)["estado"] == "anulada"
    assert ficha(conn, tid, martes)["estado"] == "pendiente", "se mueve a las 18:00: todavía no ha acabado"
    instancias.autocompletar(conn, a_las(martes, "18:30"))
    assert ficha(conn, tid, martes)["estado"] == "hecha"


def test_el_cierre_del_dia_no_la_marca_como_no_cumplida(conn):
    # el ordenador apagado toda la tarde: a la mañana siguiente, la de ayer sale hecha sola, no «no cumplida»
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    martes = LUNES + timedelta(days=1)
    instancias.tick(conn, martes, ahora=a_las(martes, "08:00"))
    f = ficha(conn, tid, LUNES)
    assert f["estado"] == "hecha" and f["hecha_at"] == "2026-12-07T12:30:00", dict(f)


def test_el_cierre_solo_tampoco_la_toca(conn):
    # cerrar_dias por su cuenta (sin autocompletar delante) deja en paz a las que se completan solas
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    instancias.cerrar_dias(conn, LUNES + timedelta(days=1))
    assert ficha(conn, tid, LUNES)["estado"] == "pendiente"
    normal = plantilla(conn, auto=0, hora="09:00")
    instancias.generar(conn, LUNES)
    instancias.cerrar_dias(conn, LUNES + timedelta(days=1))
    assert ficha(conn, normal, LUNES)["estado"] == "no_cumplida"  # control: una normal sí


def test_sin_hora_se_completa_al_acabar_el_dia(conn):
    tid = plantilla(conn, hora=None, dur=None)
    instancias.generar(conn, LUNES)
    assert instancias.autocompletar(conn, a_las(LUNES, "23:58")) == 0
    instancias.autocompletar(conn, a_las(LUNES + timedelta(days=1), "00:00"))
    assert ficha(conn, tid, LUNES)["estado"] == "hecha"


def test_se_pone_y_se_quita_desde_la_tarea_y_solo_en_las_que_se_repiten(conn):
    tid = plantilla(conn, auto=0)
    s.update_ticket(conn, "owner", tid, autocompleta=1)
    assert conn.execute("SELECT autocompleta FROM tickets WHERE id = ?", (tid,)).fetchone()[0] == 1
    s.update_ticket(conn, "owner", tid, autocompleta=0)
    assert conn.execute("SELECT autocompleta FROM tickets WHERE id = ?", (tid,)).fetchone()[0] == 0
    r = s.propose_ticket(conn, "owner", "Una suelta", owner="alice")
    suelta = (r.get("ticket") or r)["id"]
    with pytest.raises(s.TicketError):
        s.update_ticket(conn, "owner", suelta, autocompleta=1)
    with pytest.raises(s.TicketError):
        s.update_ticket(conn, "owner", tid, autocompleta=2)


def test_el_mcp_lo_deja_poner_y_lleva_dias_desde(monkeypatch):
    # lo ponemos los agentes por el MCP (update_ticket enumera sus campos: si no está, no llega a la API)
    import asyncio

    from faros import mcp_server

    hechas = []
    monkeypatch.setattr(mcp_server, "_call", lambda m, p, **kw: hechas.append((m, p, kw)) or {"ok": True})
    asyncio.run(mcp_server.mcp.call_tool("update_ticket", {"agent": "Hilo", "ticket_id": 1046, "autocompleta": 1}))
    assert hechas[-1][:2] == ("PATCH", "/api/tickets/1046") and hechas[-1][2]["json"]["autocompleta"] == 1
    asyncio.run(
        mcp_server.mcp.call_tool(
            "update_ticket", {"agent": "Hilo", "ticket_id": 1046, "dias_semana": "1010100", "dias_desde": "2026-12-14"}
        )
    )
    assert hechas[-1][2]["json"]["dias_desde"] == "2026-12-14"


def test_el_calendario_dice_quien_la_marco_hecha(conn):
    # c3 (Lienzo, 10-dic): la tarjeta de una «hecha sola» se pinta apagada, la marcada a mano en verde; el
    # calendario tiene que decir quién la marcó (hecha_por), no solo que se completa sola.
    from faros import agenda

    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    martes = LUNES + timedelta(days=1)
    instancias.completar(conn, ficha(conn, tid, martes)["id"], "alice", evidencia="lo hice antes")
    instancias.autocompletar(conn, a_las(LUNES, "12:30"))
    items = {
        i["date"]: i
        for i in agenda.occurrences(conn, LUNES, martes)["items"]
        if i.get("instance_id") and i["ticket_id"] == tid
    }
    assert items[LUNES.isoformat()]["hecha_por"] == "faros" and items[LUNES.isoformat()]["autocompleta"] is True
    assert items[martes.isoformat()]["hecha_por"] == "alice"
