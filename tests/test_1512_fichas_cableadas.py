"""#1512 (c2 de #1485): las fichas por día cableadas al resto de FarOS.

c1 (#1505) dejó la plantilla y sus fichas en la base. Aquí se prueba que el resto de la casa las usa:
- la agenda pinta las FICHAS (ni proyecciones ni parejas): la movida en su día nuevo, la anulada no sale, la de
  otro dueño por un día sale en el carril de ese dueño;
- el timbre suena a la hora movida de un día y no suena una ficha hecha ni una no cumplida; una franja es una
  invitación (rato libre) sin tener que apuntarla en timbre_tiempo_libre;
- my_board trae las fichas de hoy y las no cumplidas de los últimos 7 días;
- el planificador genera y cierra una vez al día, y una recurrente recién creada tiene ya sus fichas;
- la API cambia un día, completa (también tarde), anula, aplica la plantilla desde una fecha (en seco y de
  verdad), y crea y borra franjas: Pepe (el dueño de la casa) las de cualquiera; cada uno, solo las suyas.
"""

import sqlite3
from datetime import date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

from faros import agenda, api, db, instancias, timbre
from faros import service as s

LUNES = date(2026, 12, 7)
HOY = date.today()
TOKEN = "t" * 32
H = {"X-FarOS-Token": TOKEN}


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def plantilla(conn, titulo="Cerrar el día", hora="17:15", owner="alice", tipo="tarea", dias_semana=None, cad=1):
    cur = conn.execute(
        "INSERT INTO tickets (title, owner, status, source, cadence_days, preferred_time, duration_min, tipo,"
        " dias_semana, created_by, created_at) VALUES (?, ?, 'accepted', 'recurrente', ?, ?, 30, ?, ?, 'owner',"
        " '2026-12-01T09:00:00')",
        (titulo, owner, cad, hora, tipo, dias_semana),
    )
    conn.commit()
    return cur.lastrowid


@pytest.mark.parametrize("dia", ["2026-12-26", "2026-12-27"])  # sábado y domingo
def test_una_serie_con_mascara_que_incluye_el_fin_de_semana_empieza_el_mismo_fin_de_semana(conn, dia):
    """21-dic: ancla() pasaba al lunes el primer día de una serie diaria aunque su máscara tuviera el sábado y el
    domingo, y se perdían las fichas de ese primer fin de semana. Los tests de esta casa que generan «hoy» caían en
    rojo los lunes, sábados y domingos."""
    tid = plantilla(conn, hora="10:00", dias_semana="1111111")
    hoy = date.fromisoformat(dia)
    instancias.generar(conn, hoy, dias=3)
    assert ficha(conn, tid, hoy) is not None
    sin_mascara = plantilla(conn, "Laborables", hora="10:00")
    instancias.generar(conn, hoy, dias=3)
    assert ficha(conn, sin_mascara, hoy) is None  # una diaria sin máscara sigue siendo de lunes a viernes


def ficha(conn, tid, fecha):
    return conn.execute(
        "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha_plantilla = ?", (tid, fecha.isoformat())
    ).fetchone()


def items(conn, desde, hasta, agent=None):
    return [i for i in agenda.occurrences(conn, desde.isoformat(), hasta.isoformat(), agent=agent)["items"]]


# --- agenda ---------------------------------------------------------------------------------------------------


def test_la_semana_ensena_una_ficha_por_dia_y_ninguna_proyeccion(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    semana = [i for i in items(conn, LUNES, LUNES + timedelta(days=6)) if i["ticket_id"] == tid]
    assert [i["date"] for i in semana] == [(LUNES + timedelta(days=k)).isoformat() for k in range(5)]
    assert all(i["kind"] == "recurrence" and not i["ghost"] and i["start"] == "17:15" for i in semana)
    assert all(i["instance_id"] and i["estado"] == "pendiente" and i["tipo"] == "tarea" for i in semana)


def test_la_movida_sale_en_su_dia_nuevo_con_el_dia_de_origen_y_la_anulada_no_sale(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    lunes, martes = ficha(conn, tid, LUNES), ficha(conn, tid, LUNES + timedelta(days=1))
    instancias.cambiar_dia(conn, lunes["id"], "owner", hoy=LUNES, fecha=LUNES + timedelta(days=2), hora="18:00")
    instancias.anular(conn, martes["id"], "owner")
    semana = [i for i in items(conn, LUNES, LUNES + timedelta(days=6)) if i["ticket_id"] == tid]
    por_dia = {}
    for i in semana:
        por_dia.setdefault(i["date"], []).append(i)
    assert LUNES.isoformat() not in por_dia and (LUNES + timedelta(days=1)).isoformat() not in por_dia
    miercoles = por_dia[(LUNES + timedelta(days=2)).isoformat()]
    movida = next(i for i in miercoles if i["instance_id"] == lunes["id"])
    assert movida["start"] == "18:00" and movida["end"] == "18:30"
    assert movida["fecha_plantilla"] == LUNES.isoformat() and movida["hora_plantilla"] == "17:15" and movida["tocada"]
    assert len(miercoles) == 2  # la movida convive con la del propio miércoles


def test_la_de_otro_dueno_por_un_dia_sale_en_el_carril_de_ese_dueno(conn):
    tid = plantilla(conn, owner="alice")
    instancias.generar(conn, LUNES)
    instancias.cambiar_dia(conn, ficha(conn, tid, LUNES)["id"], "owner", hoy=LUNES, owner="bob", titulo="Cubre Bob")
    de_bob = items(conn, LUNES, LUNES, agent="bob")
    assert [(i["ticket_id"], i["owner"], i["title"]) for i in de_bob] == [(tid, "bob", "Cubre Bob")]
    assert [i for i in items(conn, LUNES, LUNES, agent="alice") if i["ticket_id"] == tid] == []


def test_la_hecha_sale_en_su_dia_como_hecha(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    instancias.completar(conn, ficha(conn, tid, LUNES)["id"], "alice")
    (it,) = [i for i in items(conn, LUNES, LUNES) if i["ticket_id"] == tid]
    assert it["estado"] == "hecha"


def test_la_hecha_tarde_lleva_su_hora_de_verdad(conn):
    # #1534 (Lienzo, c3): sin hecha_at la app no puede pintar «hecha tarde · a las 19:40».
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    lunes, martes = ficha(conn, tid, LUNES), ficha(conn, tid, LUNES + timedelta(days=1))
    instancias.completar(conn, lunes["id"], "alice", ahora="2026-12-08T19:40:00")
    por_id = {i["instance_id"]: i for i in items(conn, LUNES, LUNES + timedelta(days=1)) if i["ticket_id"] == tid}
    assert por_id[lunes["id"]]["hecha_at"] == "2026-12-08T19:40:00"
    assert por_id[martes["id"]]["hecha_at"] is None  # la pendiente lo trae, vacío


# --- timbre ---------------------------------------------------------------------------------------------------


def a_las(h, m=0, seg=10):
    return datetime.combine(HOY, time(h, m, seg))


def test_el_timbre_suena_a_la_hora_movida_de_un_dia(conn):
    tid = plantilla(conn, hora="10:00", dias_semana="1111111")
    instancias.generar(conn, HOY)
    instancias.cambiar_dia(conn, ficha(conn, tid, HOY)["id"], "alice", hoy=HOY, hora="11:05")
    t = timbre.Timbre(ahora=a_las(9, 58))
    assert t.preparar(conn, a_las(10, 0))["pendientes"] == {}
    plan = t.preparar(conn, a_las(11, 5))
    assert [i["ticket_id"] for i in plan["pendientes"]["alice"]] == [tid]


def test_no_suena_una_ficha_hecha_ni_una_no_cumplida(conn):
    hecha = plantilla(conn, "Hecha antes", hora="10:00", dias_semana="1111111")
    nc = plantilla(conn, "No cumplida", hora="10:00", dias_semana="1111111")
    instancias.generar(conn, HOY - timedelta(days=1))
    instancias.completar(conn, ficha(conn, hecha, HOY)["id"], "alice")
    ayer = ficha(conn, nc, HOY - timedelta(days=1))
    instancias.cerrar_dias(conn, HOY)  # la de ayer queda no cumplida
    instancias.cambiar_dia(conn, ayer["id"], "alice", hoy=HOY + timedelta(days=1), fecha=HOY)  # a hoy, sin reabrir
    assert conn.execute("SELECT estado FROM ticket_instances WHERE id = ?", (ayer["id"],)).fetchone()[0] == (
        "no_cumplida"
    )
    instancias.anular(conn, ficha(conn, nc, HOY)["id"], "alice")
    t = timbre.Timbre(ahora=a_las(9, 58))
    assert t.preparar(conn, a_las(10, 0))["pendientes"] == {}


def test_una_franja_es_una_invitacion_sin_apuntarla_en_tiempo_libre(conn):
    plantilla(conn, "Rato a elegir", hora="12:30", tipo="franja", dias_semana="1111111")
    instancias.generar(conn, HOY)
    t = timbre.Timbre(ahora=a_las(12, 28))
    plan = t.preparar(conn, a_las(12, 30))
    assert "alice" in plan["libres"]
    assert t.avisos(plan)["alice"].startswith("Son las 12:30: empieza tu rato libre")


# --- my_board -------------------------------------------------------------------------------------------------


def test_my_board_trae_las_de_hoy_y_las_no_cumplidas_de_la_semana(conn):
    tid = plantilla(conn, dias_semana="1111111")
    plantilla(conn, "Rato libre", hora="12:00", tipo="franja", dias_semana="1111111")
    instancias.generar(conn, HOY - timedelta(days=9))
    instancias.cerrar_dias(conn, HOY)
    b = s.my_board(conn, "alice")
    assert {f["titulo"] for f in b["fichas_de_hoy"]} == {"Cerrar el día", "Rato libre"}
    assert all(f["fecha"] == HOY.isoformat() for f in b["fichas_de_hoy"])
    nc = b["no_cumplidas"]
    assert [f["fecha"] for f in nc] == [(HOY - timedelta(days=k)).isoformat() for k in range(1, 8)]
    assert all(f["template_id"] == tid and f["instance_id"] for f in nc)
    assert "due_recurrentes" not in b and "recurrentes_al_dia" not in b
    assert [p["id"] for p in b["plantillas"]] == [tid, tid + 1]


# --- planificador y alta --------------------------------------------------------------------------------------


def test_el_tick_diario_genera_y_cierra_una_vez_al_dia(conn):
    tid = plantilla(conn)
    a = instancias.tick(conn, LUNES)
    assert a["generadas"] == 20 and a["cerradas"] == 0
    assert instancias.tick(conn, LUNES) == {"generadas": 0, "autocompletadas": 0, "cerradas": 0}  # #1547
    b = instancias.tick(conn, LUNES + timedelta(days=1))
    assert b == {"generadas": 1, "autocompletadas": 0, "cerradas": 1}
    assert ficha(conn, tid, LUNES)["estado"] == "no_cumplida"


def test_una_agentica_recurrente_no_tiene_fichas(conn):
    """Las agénticas tienen su calendario en Agentes (decisión 4): ni fichas ni sitio en la agenda."""
    tid = plantilla(conn)
    conn.execute("UPDATE tickets SET kind = 'agentic' WHERE id = ?", (tid,))
    assert instancias.generar(conn, LUNES) == 0


def test_una_recurrente_recien_creada_tiene_ya_sus_fichas(conn):
    t = s.propose_ticket(
        conn, "owner", "Regar", owner="alice", cadence_days=1, preferred_time="09:00", auto_accept=True
    )["ticket"]
    n = conn.execute("SELECT COUNT(*) FROM ticket_instances WHERE template_id = ?", (t["id"],)).fetchone()[0]
    assert n >= 19  # 4 semanas de laborables, empezando hoy (hoy puede ser fin de semana)


# --- API ------------------------------------------------------------------------------------------------------


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "load_token", lambda: TOKEN)
    db.connect(tmp_path / "t.db").close()
    c = sqlite3.connect(str(tmp_path / "t.db"), check_same_thread=False)
    c.row_factory = sqlite3.Row
    yield TestClient(api.create_app(c)), c
    c.close()


def test_api_cambia_un_dia_completa_tarde_y_anula(cli):
    cl, c = cli
    tid = plantilla(c)
    instancias.generar(c, LUNES)
    lun, mar, mie = (ficha(c, tid, LUNES + timedelta(days=k))["id"] for k in range(3))
    r = cl.patch(f"/api/fichas/{lun}", headers=H, json={"agent": "owner", "hora": "18:00", "titulo": "Hoy distinto"})
    assert r.status_code == 200, r.text
    assert (r.json()["hora"], r.json()["titulo"], r.json()["tocada"]) == ("18:00", "Hoy distinto", 1)
    instancias.cerrar_dias(c, LUNES + timedelta(days=2))  # lunes y martes, no cumplidas
    r = cl.post(f"/api/fichas/{mar}/completar", headers=H, json={"agent": "alice", "evidencia": "se me pasó"})
    assert r.status_code == 200 and r.json()["estado"] == "hecha" and r.json()["hecha_at"]
    r = cl.post(f"/api/fichas/{mie}/anular", headers=H, json={"agent": "alice"})
    assert r.status_code == 200 and r.json()["estado"] == "anulada"
    r = cl.post(f"/api/fichas/{mie}/completar", headers=H, json={"agent": "alice"})
    assert r.status_code == 400 and "anulada" in r.text
    r = cl.get("/api/fichas", headers=H, params={"from": LUNES.isoformat(), "to": LUNES.isoformat()})
    assert [f["titulo"] for f in r.json()] == ["Hoy distinto"]


def test_api_aplica_la_plantilla_desde_un_dia_en_seco_y_de_verdad(cli):
    cl, c = cli
    tid = plantilla(c)
    instancias.generar(c, LUNES)
    jueves = LUNES + timedelta(days=3)
    instancias.cambiar_dia(c, ficha(c, tid, jueves + timedelta(days=1))["id"], "owner", hoy=LUNES, hora="16:00")
    body = {"agent": "owner", "desde": jueves.isoformat(), "cambios": {"preferred_time": "17:30"}, "dry_run": True}
    seco = cl.post(f"/api/plantillas/{tid}/aplicar", headers=H, json=body)
    assert seco.status_code == 200, seco.text
    # del jueves 10 al viernes 1 de enero hay 17 laborables; el viernes 11 está tocado
    assert len(seco.json()["cambian"]) == 16 and [x["motivo"] for x in seco.json()["se_quedan"]] == ["tocada"]
    assert ficha(c, tid, jueves)["hora"] == "17:15"  # en seco no cambia nada
    de_verdad = cl.post(f"/api/plantillas/{tid}/aplicar", headers=H, json={**body, "dry_run": False})
    assert de_verdad.json() == seco.json()
    assert ficha(c, tid, jueves)["hora"] == "17:30" and ficha(c, tid, LUNES)["hora"] == "17:15"
    r = cl.post(f"/api/plantillas/{tid}/terminar", headers=H, json={"agent": "owner", "desde": jueves.isoformat()})
    assert r.status_code == 200 and len(r.json()["se_anulan"]) == 17  # la tocada también estaba pendiente


def test_api_crea_y_borra_franjas_pepe_las_de_todos_y_cada_uno_las_suyas(cli):
    cl, c = cli
    base = {
        "titulo": "Rato a elegir",
        "hora": "15:00",
        "duracion_min": 60,
        "dias_semana": "1111100",
        "desde": LUNES.isoformat(),
    }
    r = cl.post("/api/franjas", headers=H, json={**base, "agent": "owner", "owner": "alice"})
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    assert r.json()["tipo"] == "franja" and r.json()["owner"] == "alice" and r.json()["fichas"] >= 15
    assert cl.post("/api/franjas", headers=H, json={**base, "agent": "bob", "owner": "alice"}).status_code == 403
    mia = cl.post("/api/franjas", headers=H, json={**base, "agent": "bob", "owner": "bob"})
    assert mia.status_code == 200
    assert cl.post(f"/api/franjas/{fid}/borrar", headers=H, json={"agent": "bob"}).status_code == 403
    hoy = date.today()
    r = cl.post(f"/api/franjas/{fid}/borrar", headers=H, json={"agent": "alice", "desde": hoy.isoformat()})
    assert r.status_code == 200
    quedan = c.execute(
        "SELECT COUNT(*) FROM ticket_instances WHERE template_id = ? AND fecha >= ? AND estado != 'anulada'",
        (fid, hoy.isoformat()),
    ).fetchone()[0]
    assert quedan == 0
    assert cl.post(f"/api/franjas/{mia.json()['id']}/borrar", headers=H, json={"agent": "owner"}).status_code == 200


# --- los caminos de siempre sobre la plantilla (MCP y app de antes de c3) ------------------------------------


def _recurrente(conn, hora="09:00", cad=1, weekday=None):
    return s.propose_ticket(
        conn, "owner", "Regar", owner="alice", cadence_days=cad, preferred_time=hora, weekday=weekday, auto_accept=True
    )["ticket"]["id"]


def _de_hoy_en_adelante(conn, tid):
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha >= ? ORDER BY fecha", (tid, HOY.isoformat())
        )
    ]


def test_completar_la_plantilla_marca_hecha_la_ficha_de_hoy_o_la_siguiente_de_su_cadencia(conn):
    diaria = _recurrente(conn)
    semanal = _recurrente(conn, cad=7, weekday=(HOY.weekday() + 2) % 7)  # la de esta semana es pasado mañana
    primera = _de_hoy_en_adelante(conn, diaria)[0]
    s.complete_ticket(conn, "alice", diaria, "command_output", "regado")
    assert conn.execute("SELECT estado, evidencia FROM ticket_instances WHERE id = ?", (primera["id"],)).fetchone()[
        :
    ] == (("hecha", "command_output: regado") if primera["fecha"] == HOY.isoformat() else ("pendiente", None))
    s.complete_ticket(conn, "alice", semanal, "command_output", "hecho")
    primera_semanal = _de_hoy_en_adelante(conn, semanal)[0]
    assert primera_semanal["fecha"] == (HOY + timedelta(days=2)).isoformat()
    assert primera_semanal["estado"] == "hecha"  # la de esta semana, aunque no sea hoy


def test_mover_la_proxima_mueve_su_ficha_y_no_la_serie(conn):
    tid = _recurrente(conn, cad=7)
    antes = _de_hoy_en_adelante(conn, tid)
    nueva = date.fromisoformat(antes[0]["fecha"]) + timedelta(days=2)
    while nueva.weekday() >= 5:  # un override en sábado o domingo salta al lunes a propósito: el test elige laborable
        nueva += timedelta(days=1)  # (fallaba los jueves y viernes; lo vio la corrida del jueves 10-dic)
    s.update_ticket(conn, "alice", tid, next_due_override=nueva.isoformat())
    despues = _de_hoy_en_adelante(conn, tid)
    assert despues[0]["id"] == antes[0]["id"] and despues[0]["fecha"] == nueva.isoformat() and despues[0]["tocada"]
    assert [f["fecha"] for f in despues[1:]] == [f["fecha"] for f in antes[1:]]


def test_editar_la_plantilla_a_la_antigua_cambia_de_hoy_en_adelante_y_respeta_las_tocadas(conn):
    tid = _recurrente(conn, hora="09:00")
    fichas = _de_hoy_en_adelante(conn, tid)
    instancias.cambiar_dia(conn, fichas[1]["id"], "alice", hoy=HOY, hora="08:00")
    s.update_ticket(conn, "alice", tid, preferred_time="10:30", owner="bob")
    despues = {f["id"]: f for f in _de_hoy_en_adelante(conn, tid)}
    assert despues[fichas[0]["id"]]["hora"] == "10:30" and despues[fichas[0]["id"]]["owner"] == "bob"
    assert despues[fichas[1]["id"]]["hora"] == "08:00" and despues[fichas[1]["id"]]["owner"] == "alice"
    assert all(f["hora"] == "10:30" for i, f in despues.items() if i not in (fichas[1]["id"],))


# --- MCP: clientes finos de la API ----------------------------------------------------------------------------


def test_mcp_fichas_y_franjas_son_clientes_finos(monkeypatch):
    import asyncio

    from faros import mcp_server

    hechas = []
    monkeypatch.setattr(mcp_server, "_call", lambda m, p, **kw: hechas.append((m, p, kw)) or {"ok": True})

    def llama(nombre, args):
        asyncio.run(mcp_server.mcp.call_tool(nombre, args))
        return hechas[-1]

    assert llama("fichas", {"from_date": "2026-12-07", "to_date": "2026-12-11", "owner": "alice"}) == (
        "GET",
        "/api/fichas",
        {"params": {"from": "2026-12-07", "to": "2026-12-11", "owner": "alice"}},
    )
    m, p, kw = llama("cambiar_ficha", {"agent": "alice", "instance_id": 5, "hora": "18:00"})
    assert (m, p, kw["json"]) == ("PATCH", "/api/fichas/5", {"agent": "alice", "hora": "18:00"})
    m, p, kw = llama("completar_ficha", {"agent": "alice", "instance_id": 5, "evidencia": "hecho"})
    assert (m, p, kw["json"]) == ("POST", "/api/fichas/5/completar", {"agent": "alice", "evidencia": "hecho"})
    assert llama("anular_ficha", {"agent": "alice", "instance_id": 5})[:2] == ("POST", "/api/fichas/5/anular")
    m, p, kw = llama(
        "aplicar_plantilla",
        {"agent": "owner", "ticket_id": 9, "desde": "2026-12-10", "cambios": {"preferred_time": "17:30"}},
    )
    assert (m, p) == ("POST", "/api/plantillas/9/aplicar") and kw["json"]["dry_run"] is True  # en seco por defecto
    m, p, kw = llama("terminar_plantilla", {"agent": "owner", "ticket_id": 9, "desde": "2026-12-10"})
    assert (m, p) == ("POST", "/api/plantillas/9/terminar") and kw["json"]["dry_run"] is True
    m, p, kw = llama("crear_franja", {"agent": "owner", "owner": "alice", "titulo": "Rato", "hora": "15:00"})
    assert (m, p) == ("POST", "/api/franjas") and kw["json"]["dias_semana"] == "1111100"
    m, p, kw = llama("borrar_franja", {"agent": "alice", "ticket_id": 9})
    assert (m, p) == ("POST", "/api/franjas/9/borrar") and kw["json"]["dry_run"] is True


def test_mcp_my_board_no_vacia_las_fichas(monkeypatch):
    """El my_board del MCP recorta cada sección con las claves de una tarea: las fichas salían llenas de None."""
    from faros import mcp_server

    f = {
        "instance_id": 3,
        "template_id": 9,
        "titulo": "Cerrar el día",
        "fecha": "2026-12-09",
        "hora": "18:00",
        "duracion_min": 30,
        "estado": "pendiente",
        "tipo": "tarea",
        "tocada": 0,
        "hora_plantilla": "18:00",
        "fecha_plantilla": "2026-12-09",
    }
    tarde = {**f, "instance_id": 4, "hora": "19:00"}
    monkeypatch.setattr(
        mcp_server, "_call", lambda m, p, **kw: {"fichas_de_hoy": [tarde, f], "no_cumplidas": [], "mine_open": []}
    )
    b = mcp_server.my_board("alice")
    assert b["fichas_de_hoy"] == [f, tarde]  # enteras, y por hora


def test_una_serie_cerrada_deja_su_historial_y_no_lo_que_venia(conn):
    tid = plantilla(conn)
    instancias.generar(conn, LUNES)
    instancias.completar(conn, ficha(conn, tid, LUNES)["id"], "alice")
    conn.execute("UPDATE tickets SET status = 'expired', closed_at = '2026-12-08T10:00:00' WHERE id = ?", (tid,))
    semana = [(i["date"], i["estado"]) for i in items(conn, LUNES, LUNES + timedelta(days=6)) if i["ticket_id"] == tid]
    assert semana == [(LUNES.isoformat(), "hecha")]


def test_al_anclar_la_serie_se_respeta_la_proxima_movida_con_override(conn):
    """Lo cazó la prueba sobre una copia de la casa (9-dic): #21, semanal del miércoles, movida al viernes con
    next_due_override, salía el miércoles. Al pasar a fichas no se pierde ningún «esta semana, otro día»."""
    tid = plantilla(conn, "Vigilancia", hora="10:00", cad=7)
    miercoles = LUNES + timedelta(days=2)
    conn.execute(
        "UPDATE tickets SET weekday = 2, next_due_override = ? WHERE id = ?",
        ((miercoles + timedelta(days=2)).isoformat(), tid),
    )
    instancias.generar(conn, miercoles)
    fechas = [
        (f["fecha"], f["fecha_plantilla"], f["tocada"])
        for f in conn.execute("SELECT * FROM ticket_instances WHERE template_id = ? ORDER BY fecha", (tid,))
    ]
    assert fechas[0] == ("2026-12-11", "2026-12-09", 1)  # la de esta semana, el viernes
    assert [f[0] for f in fechas[1:]] == ["2026-12-16", "2026-12-23", "2026-12-30"]  # la serie, en miércoles
    instancias.generar(conn, miercoles)  # otra vuelta no mueve nada más
    otra = [
        (f["fecha"], f["fecha_plantilla"], f["tocada"])
        for f in conn.execute("SELECT * FROM ticket_instances WHERE template_id = ? ORDER BY fecha", (tid,))
    ]
    assert otra == fechas


def test_tambien_cuando_la_migracion_ya_anclo_la_serie(conn):
    """La migración 21 pone serie_desde a todas las vivas antes del primer generar: el override va igual."""
    tid = plantilla(conn, "Vigilancia", hora="10:00", cad=7)
    miercoles = LUNES + timedelta(days=2)
    conn.execute(
        "UPDATE tickets SET weekday = 2, serie_desde = ?, next_due_override = '2026-12-11' WHERE id = ?",
        (miercoles.isoformat(), tid),
    )
    instancias.generar(conn, miercoles)
    assert ficha(conn, tid, miercoles)["fecha"] == "2026-12-11"


def test_un_override_ya_pasado_no_mueve_nada(conn):
    tid = plantilla(conn, cad=7)
    conn.execute("UPDATE tickets SET weekday = 0, next_due_override = '2026-11-30' WHERE id = ?", (tid,))
    instancias.generar(conn, LUNES)
    assert ficha(conn, tid, LUNES)["fecha"] == LUNES.isoformat()


def test_hecha_la_movida_la_siguiente_vuelta_no_se_trae_la_de_la_semana_que_viene(conn):
    """completar_ficha no borra el next_due_override de la plantilla: el viernes, con la movida ya hecha, otra vuelta
    del planificador no puede coger la pendiente del miércoles siguiente y traerla al viernes."""
    tid = plantilla(conn, "Vigilancia", hora="10:00", cad=7)
    miercoles, viernes = LUNES + timedelta(days=2), LUNES + timedelta(days=4)
    conn.execute("UPDATE tickets SET weekday = 2, next_due_override = ? WHERE id = ?", (viernes.isoformat(), tid))
    instancias.generar(conn, miercoles)
    instancias.completar(conn, ficha(conn, tid, miercoles)["id"], "alice")
    instancias.generar(conn, viernes)
    assert ficha(conn, tid, miercoles + timedelta(days=7))["fecha"] == "2026-12-16"


# --- convertir en franja y cambiar los días (para pasar la casa a fichas, #1514) ------------------------------


def _recurrente_de(conn, owner="alice", hora="12:00"):
    return s.propose_ticket(
        conn, "owner", "Rato a elegir", owner=owner, cadence_days=1, preferred_time=hora, auto_accept=True
    )["ticket"]["id"]


def test_convertir_en_franja_las_propias_y_pepe_las_de_todos(conn):
    tid = _recurrente_de(conn, "alice")
    with pytest.raises(s.TicketError, match="franjas de alice"):
        s.update_ticket(conn, "bob", tid, tipo="franja")
    assert s.update_ticket(conn, "alice", tid, tipo="franja")["tipo"] == "franja"
    otra = _recurrente_de(conn, "bob")
    assert s.update_ticket(conn, "owner", otra, tipo="franja")["tipo"] == "franja"
    # una franja no se cierra como no cumplida
    instancias.cerrar_dias(conn, HOY + timedelta(days=40))
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM ticket_instances WHERE template_id = ? AND estado = 'no_cumplida'", (tid,)
        ).fetchone()[0]
        == 0
    )


def test_tipo_y_dias_solo_en_las_que_se_repiten_y_con_valores_validos(conn):
    suelta = s.propose_ticket(conn, "owner", "Una vez", owner="alice", auto_accept=True)["ticket"]["id"]
    with pytest.raises(s.TicketError, match="se repiten"):
        s.update_ticket(conn, "alice", suelta, tipo="franja")
    tid = _recurrente_de(conn)
    with pytest.raises(s.TicketError, match="tipo"):
        s.update_ticket(conn, "alice", tid, tipo="otra")
    for malo in ("111110", "11111a0", "0000000"):
        with pytest.raises(s.TicketError, match="dias_semana"):
            s.update_ticket(conn, "alice", tid, dias_semana=malo)


def test_cambiar_los_dias_anula_lo_que_sobra_y_respeta_las_tocadas(conn):
    tid = _recurrente_de(conn, hora="15:00")
    s.update_ticket(conn, "alice", tid, dias_semana="1111111")  # todos los días: salen sábados y domingos
    fichas = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha >= ? ORDER BY fecha", (tid, HOY.isoformat())
        )
    ]
    assert {date.fromisoformat(f["fecha"]).weekday() for f in fichas} == set(range(7))
    martes = next(f for f in fichas if date.fromisoformat(f["fecha"]).weekday() == 1)
    instancias.cambiar_dia(conn, martes["id"], "alice", hoy=HOY, hora="16:00")  # un martes tocado a mano
    s.update_ticket(conn, "alice", tid, dias_semana="1010100")  # lunes, miércoles y viernes
    vivas = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha >= ? AND estado != 'anulada'",
            (tid, HOY.isoformat()),
        )
    ]
    dias = {date.fromisoformat(f["fecha"]).weekday() for f in vivas if not f["tocada"]}
    assert dias <= {0, 2, 4} and dias
    assert any(f["id"] == martes["id"] for f in vivas)  # la tocada se queda


def test_api_y_mcp_cambian_tipo_y_dias(cli, monkeypatch):
    cl, c = cli
    tid = _recurrente_de(c)
    r = cl.patch(f"/api/tickets/{tid}", headers=H, json={"agent": "owner", "tipo": "franja", "dias_semana": "1111100"})
    assert r.status_code == 200, r.text
    assert (r.json()["tipo"], r.json()["dias_semana"]) == ("franja", "1111100")
    r = cl.patch(f"/api/tickets/{tid}", headers=H, json={"agent": "bob", "tipo": "tarea"})
    assert r.status_code == 403
    from faros import mcp_server

    hechas = []
    monkeypatch.setattr(mcp_server, "_call", lambda m, p, **kw: hechas.append((m, p, kw)) or {"ok": True})
    mcp_server.update_ticket("owner", tid, tipo="franja", dias_semana="1111100")
    assert hechas[-1][2]["json"] == {"agent": "owner", "tipo": "franja", "dias_semana": "1111100"}
