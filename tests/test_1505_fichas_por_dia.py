"""#1505 (c1 de #1485): las tareas que se repiten = PLANTILLA + una FICHA por día.

Lo que decidió Pepe y lo que se prueba aquí (la app, la agenda y el timbre son piezas siguientes):
- 3-dic: se generan 4 semanas; un día no hecho queda NO CUMPLIDO en su día y no se arrastra; cambiar la
  plantilla cambia los días que siguen como ella y respeta los movidos a mano.
- 7-dic 09:31: una ficha se puede marcar como hecha ANTES de su día, y una no cumplida se pasa A MANO a hecha.
- 7-dic 12:45: una ficha se puede mover a OTRO DÍA (la del lunes al miércoles si el lunes no había ordenador).
- 7-dic 12:53 (Lienzo y Hilo): el cambio de plantilla lleva fecha de inicio; «quitar este día» = anulada (no
  se borra, para que el generador no la vuelva a crear); «dejar de repetirla» = fecha de fin.
- Las diarias son de lunes a viernes: el generador no crea fichas en fin de semana (Lienzo, 7-dic).
- Una franja (tipo «franja») no tiene estado: el cierre del día no la toca.
"""

import os
import shutil
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from faros import db, instancias

LUNES = date(2026, 12, 7)  # lunes
SABADO = date(2026, 12, 12)


def _conn():
    return db.connect(":memory:")


def _plantilla(
    conn,
    titulo="Cerrar el día",
    cadencia=1,
    hora="17:15",
    owner="alice",
    weekday=None,
    last_done=None,
    tipo="tarea",
    dias_semana=None,
    expires_at=None,
    status="accepted",
):
    cur = conn.execute(
        "INSERT INTO tickets (title, owner, status, source, cadence_days, weekday, preferred_time, duration_min,"
        " last_done_at, tipo, dias_semana, expires_at, created_by, created_at)"
        " VALUES (?, ?, ?, 'recurrente', ?, ?, ?, 30, ?, ?, ?, ?, 'owner', '2026-12-01T09:00:00')",
        (titulo, owner, status, cadencia, weekday, hora, last_done, tipo, dias_semana, expires_at),
    )
    conn.commit()
    return cur.lastrowid


def _fichas(conn, tid, estado=None):
    q = "SELECT * FROM ticket_instances WHERE template_id = ?"
    args = [tid]
    if estado:
        q += " AND estado = ?"
        args.append(estado)
    return [dict(r) for r in conn.execute(q + " ORDER BY fecha, id", args)]


# --- generar -------------------------------------------------------------------------------------------------


def test_genera_cuatro_semanas_de_laborables_y_es_idempotente():
    conn = _conn()
    tid = _plantilla(conn)
    n1 = instancias.generar(conn, LUNES)
    n2 = instancias.generar(conn, LUNES)
    fs = _fichas(conn, tid)
    assert n1 == 20 and n2 == 0  # 4 semanas de lunes a viernes, y la segunda pasada no añade nada
    assert len(fs) == 20
    assert all(date.fromisoformat(f["fecha"]).weekday() < 5 for f in fs)
    assert fs[0]["fecha"] == "2026-12-07" and fs[-1]["fecha"] == "2027-01-01"
    assert {f["hora"] for f in fs} == {"17:15"} and {f["owner"] for f in fs} == {"alice"}
    assert {f["estado"] for f in fs} == {"pendiente"}


def test_una_diaria_no_crea_fichas_en_fin_de_semana_aunque_el_rango_empiece_en_sabado():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, SABADO, dias=2)  # sábado y domingo
    assert _fichas(conn, tid) == []


def test_semanal_anclada_sale_en_su_dia():
    conn = _conn()
    tid = _plantilla(conn, titulo="Reunión del lunes", cadencia=7, weekday=0, hora="09:00")
    instancias.generar(conn, LUNES + timedelta(days=2))  # se genera un miércoles
    fs = _fichas(conn, tid)
    assert [f["fecha"] for f in fs] == ["2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"]


def test_quincenal_no_se_desplaza_al_generar_otro_dia():
    conn = _conn()
    tid = _plantilla(conn, titulo="Retro quincenal", cadencia=14, weekday=3, last_done="2026-12-03T10:00:00")
    instancias.generar(conn, LUNES)
    antes = [f["fecha"] for f in _fichas(conn, tid)]
    # cambia last_done (se completa algo de la plantilla, como hoy) y se vuelve a generar al día siguiente
    conn.execute("UPDATE tickets SET last_done_at = '2026-12-08T10:00:00' WHERE id = ?", (tid,))
    instancias.generar(conn, LUNES + timedelta(days=1))
    despues = [f["fecha"] for f in _fichas(conn, tid)]
    assert antes == ["2026-12-17", "2026-12-31"]
    assert despues[: len(antes)] == antes and len(set(despues)) == len(despues)


def test_franja_con_dias_de_la_semana():
    conn = _conn()
    tid = _plantilla(conn, titulo="Descanso", tipo="franja", dias_semana="1010100", hora="12:00")  # L, X, V
    instancias.generar(conn, LUNES, dias=7)
    assert [f["fecha"] for f in _fichas(conn, tid)] == ["2026-12-07", "2026-12-09", "2026-12-11"]


def test_no_genera_despues_de_que_caduque_ni_de_plantillas_cerradas():
    conn = _conn()
    viva = _plantilla(conn, expires_at="2026-12-09T23:59:00")
    cerrada = _plantilla(conn, titulo="Vieja", status="rejected")
    instancias.generar(conn, LUNES)
    assert [f["fecha"] for f in _fichas(conn, viva)] == ["2026-12-07", "2026-12-08", "2026-12-09"]
    assert _fichas(conn, cerrada) == []


# --- cerrar el día -------------------------------------------------------------------------------------------


def test_cierre_del_dia_marca_no_cumplida_solo_lo_pendiente_de_dias_pasados():
    conn = _conn()
    tarea = _plantilla(conn)
    franja = _plantilla(conn, titulo="Siesta", tipo="franja", hora="14:00")
    instancias.generar(conn, LUNES)
    lunes = _fichas(conn, tarea)[0]
    martes = _fichas(conn, tarea)[1]
    instancias.completar(conn, martes["id"], por="alice", ahora="2026-12-08T17:20:00")
    n = instancias.cerrar_dias(conn, LUNES + timedelta(days=2))  # miércoles
    assert n == 1
    assert _fichas(conn, tarea)[0]["estado"] == "no_cumplida" and _fichas(conn, tarea)[0]["id"] == lunes["id"]
    assert _fichas(conn, tarea)[1]["estado"] == "hecha"
    assert _fichas(conn, tarea)[2]["estado"] == "pendiente"  # el miércoles es hoy: no se toca
    assert {f["estado"] for f in _fichas(conn, franja)} == {"pendiente"}  # una franja no tiene estado
    assert instancias.cerrar_dias(conn, LUNES + timedelta(days=2)) == 0


# --- completar -----------------------------------------------------------------------------------------------


def test_se_puede_completar_antes_de_su_dia_y_pasar_una_no_cumplida_a_hecha():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    futura = _fichas(conn, tid)[3]  # jueves
    instancias.completar(conn, futura["id"], por="alice", ahora="2026-12-07T10:00:00")
    instancias.cerrar_dias(conn, LUNES + timedelta(days=1))
    lunes = _fichas(conn, tid)[0]
    assert lunes["estado"] == "no_cumplida"
    instancias.completar(conn, lunes["id"], por="owner", ahora="2026-12-08T19:40:00", evidencia="hecho tarde")
    fs = _fichas(conn, tid)
    assert fs[3]["estado"] == "hecha" and fs[3]["hecha_at"] == "2026-12-07T10:00:00"
    assert fs[0]["estado"] == "hecha" and fs[0]["hecha_at"] == "2026-12-08T19:40:00" and fs[0]["hecha_por"] == "owner"
    assert instancias.cerrar_dias(conn, LUNES + timedelta(days=5)) == 3  # mar, mié y vie; el lunes hecho no vuelve
    assert _fichas(conn, tid)[0]["estado"] == "hecha"


def test_una_anulada_no_se_completa():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES, dias=1)
    f = _fichas(conn, tid)[0]
    instancias.anular(conn, f["id"], por="alice")
    with pytest.raises(instancias.FichaError):
        instancias.completar(conn, f["id"], por="alice")


# --- mover y anular ------------------------------------------------------------------------------------------


def test_mover_la_del_lunes_al_miercoles_aunque_este_no_cumplida():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    instancias.cerrar_dias(conn, LUNES + timedelta(days=1))  # martes: el lunes queda no cumplido
    lunes = _fichas(conn, tid)[0]
    assert lunes["estado"] == "no_cumplida"
    instancias.cambiar_dia(conn, lunes["id"], fecha="2026-12-09", por="owner", hoy=LUNES + timedelta(days=1))
    instancias.generar(conn, LUNES + timedelta(days=1))
    movida = conn.execute("SELECT * FROM ticket_instances WHERE id = ?", (lunes["id"],)).fetchone()
    assert movida["fecha"] == "2026-12-09" and movida["fecha_plantilla"] == "2026-12-07"
    assert movida["estado"] == "pendiente" and movida["tocada"] == 1
    miercoles = [f for f in _fichas(conn, tid) if f["fecha"] == "2026-12-09"]
    assert len(miercoles) == 2  # la suya y la del lunes
    assert not [f for f in _fichas(conn, tid) if f["fecha"] == "2026-12-07"]  # no se vuelve a crear la del lunes


def test_mover_la_hora_de_un_dia_solo_mueve_ese_dia():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    jueves = _fichas(conn, tid)[3]
    instancias.cambiar_dia(conn, jueves["id"], hora="16:30", por="owner", hoy=LUNES)
    fs = _fichas(conn, tid)
    assert fs[3]["hora"] == "16:30" and fs[3]["tocada"] == 1
    assert {f["hora"] for i, f in enumerate(fs) if i != 3} == {"17:15"}
    plantilla = conn.execute("SELECT preferred_time FROM tickets WHERE id = ?", (tid,)).fetchone()
    assert plantilla["preferred_time"] == "17:15"


def test_quitar_un_dia_lo_anula_y_el_generador_no_lo_vuelve_a_crear():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    martes = _fichas(conn, tid)[1]
    instancias.anular(conn, martes["id"], por="alice")
    instancias.generar(conn, LUNES)
    fs = _fichas(conn, tid)
    assert len(fs) == 20 and fs[1]["estado"] == "anulada"
    hist = conn.execute("SELECT accion, por FROM ticket_instance_history WHERE instance_id = ?", (martes["id"],))
    assert [tuple(h) for h in hist] == [("anular", "alice")]


# --- cambiar la plantilla desde un día -----------------------------------------------------------------------


def test_cambiar_la_plantilla_desde_el_jueves_respeta_los_movidos_y_los_anteriores():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    fs = _fichas(conn, tid)
    instancias.cambiar_dia(conn, fs[4]["id"], hora="16:00", por="owner", hoy=LUNES)  # viernes 11, movido a mano
    cuenta = instancias.aplicar_plantilla(
        conn, tid, {"preferred_time": "17:00"}, desde="2026-12-10", por="owner", dry_run=True
    )
    assert len(cuenta["cambian"]) == 16  # 17 laborables del jueves 10 al 1 de enero, menos el viernes 11 movido
    assert [q["fecha"] for q in cuenta["se_quedan"] if q["motivo"] == "tocada"] == ["2026-12-11"]
    assert {f["hora"] for f in _fichas(conn, tid)} == {"17:15", "16:00"}  # en seco no se cambia nada
    instancias.aplicar_plantilla(conn, tid, {"preferred_time": "17:00"}, desde="2026-12-10", por="owner")
    fs = _fichas(conn, tid)
    assert [f["hora"] for f in fs[:3]] == ["17:15"] * 3  # lunes a miércoles, antes del desde
    assert fs[3]["hora"] == "17:00" and fs[4]["hora"] == "16:00"
    assert conn.execute("SELECT preferred_time FROM tickets WHERE id = ?", (tid,)).fetchone()[0] == "17:00"


def test_dejar_de_repetirla_desde_un_dia_anula_lo_pendiente_y_no_genera_mas():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    instancias.completar(conn, _fichas(conn, tid)[5]["id"], por="alice", ahora="2026-12-07T09:00:00")  # lun 14
    cuenta = instancias.terminar_plantilla(conn, tid, desde="2026-12-10", por="owner", dry_run=True)
    assert len(cuenta["se_anulan"]) == 16  # 17 desde el jueves 10 menos la ya hecha
    instancias.terminar_plantilla(conn, tid, desde="2026-12-10", por="owner")
    instancias.generar(conn, LUNES + timedelta(days=30))
    fs = _fichas(conn, tid)
    assert len(fs) == 20
    assert all(f["estado"] == "anulada" for f in fs if f["fecha"] >= "2026-12-10" and f["id"] != fs[5]["id"])
    assert fs[5]["estado"] == "hecha"
    assert conn.execute("SELECT serie_hasta FROM tickets WHERE id = ?", (tid,)).fetchone()[0] == "2026-12-09"


# --- la migración sobre una copia de la base de la casa ------------------------------------------------------

CASA = Path(os.path.expandvars(r"%LOCALAPPDATA%\AgenticOS\agenticos.db"))


_COLUMNAS_V21_V22 = ("tipo", "dias_semana", "serie_desde", "serie_hasta", "autocompleta")


def _bajar_a_v20(path: Path) -> None:
    """#1575: desde el 11-dic la casa ya está en el 22 y su copia no tiene nada que migrar. La devolvemos a la
    forma del 20 (sin las columnas de la 21 y la 22, sin las tablas de fichas y sin sus filas de schema_version),
    para que el test siga probando la migración 21 sobre los datos de verdad, esté la casa como esté."""
    c = sqlite3.connect(path)
    if c.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] < 21:
        c.close()
        return
    c.execute("PRAGMA foreign_keys = OFF")
    for nombre, sql in c.execute("SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='tickets'"):
        if sql and any(col in sql for col in _COLUMNAS_V21_V22):
            c.execute(f"DROP INDEX {nombre}")
    columnas = {r[1] for r in c.execute("PRAGMA table_info(tickets)")}
    for col in _COLUMNAS_V21_V22:
        if col in columnas:
            c.execute(f"ALTER TABLE tickets DROP COLUMN {col}")
    c.execute("DROP TABLE IF EXISTS ticket_instance_history")
    c.execute("DROP TABLE IF EXISTS ticket_instances")
    c.execute("DELETE FROM schema_version WHERE version >= 21")
    c.commit()
    c.close()


@pytest.mark.skipif(not CASA.exists(), reason="sin la base de la casa (CI)")
def test_migracion_21_sobre_una_copia_de_la_casa(tmp_path):
    copia = tmp_path / "casa_copia.db"
    src = sqlite3.connect(f"file:{CASA}?mode=ro", uri=True)
    dst = sqlite3.connect(copia)
    src.backup(dst)
    src.close()
    dst.close()
    _bajar_a_v20(copia)
    assert sqlite3.connect(copia).execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 20
    vivas_antes = (
        sqlite3.connect(copia)
        .execute("SELECT id FROM tickets WHERE cadence_days > 0 AND status NOT IN ('verified','rejected','expired')")
        .fetchall()
    )
    conn = db.connect(copia)
    assert db.schema_version(conn) == db.SCHEMA_VERSION >= 21  # la 22 (#1547) solo añade una columna
    assert list((tmp_path / "backups").glob("*")), "sin copia previa a la migración"
    vivas = conn.execute(
        "SELECT id, serie_desde, tipo FROM tickets WHERE cadence_days > 0"
        " AND status NOT IN ('verified','rejected','expired')"
    ).fetchall()
    assert len(vivas) == len(vivas_antes) and all(v["serie_desde"] for v in vivas)
    assert {v["tipo"] for v in vivas} == {"tarea"}  # pasar las franjas es c4, con cada dueño
    n1 = instancias.generar(conn, LUNES)
    n2 = instancias.generar(conn, LUNES)
    assert n1 > 0 and n2 == 0
    conn.close()
    shutil.rmtree(tmp_path / "backups", ignore_errors=True)


# --- el CONTENIDO también, solo un día o desde un día (Pepe, 7-dic 12:53) -----------------------------------


def test_cambiar_el_titulo_solo_de_un_dia():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    jueves = _fichas(conn, tid)[3]
    instancias.cambiar_dia(conn, jueves["id"], titulo="Cerrar el día (corto, hay reunión)", por="owner", hoy=LUNES)
    vistas = instancias.fichas(conn, "2026-12-07", "2026-12-11")
    titulos = [v["titulo"] for v in vistas if v["template_id"] == tid]
    assert titulos == ["Cerrar el día"] * 3 + ["Cerrar el día (corto, hay reunión)", "Cerrar el día"]
    jueves_v = [v for v in vistas if v["id"] == jueves["id"]][0]
    assert jueves_v["tocada"] == 1 and jueves_v["hora_plantilla"] == "17:15"


def test_cambiar_el_contenido_desde_un_dia_no_reescribe_el_historial():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    fs = _fichas(conn, tid)
    instancias.completar(conn, fs[0]["id"], por="alice", ahora="2026-12-07T17:30:00")
    instancias.cambiar_dia(conn, fs[4]["id"], titulo="Viernes: cierre de semana", por="owner", hoy=LUNES)
    instancias.aplicar_plantilla(conn, tid, {"title": "Cerrar el día y planificar"}, desde="2026-12-10", por="owner")
    vistas = {v["fecha"]: v["titulo"] for v in instancias.fichas(conn, "2026-12-07", "2026-12-14")}
    assert vistas["2026-12-07"] == "Cerrar el día"  # hecha antes del cambio: conserva su texto
    assert vistas["2026-12-08"] == "Cerrar el día"  # anterior al desde
    assert vistas["2026-12-10"] == "Cerrar el día y planificar"
    assert vistas["2026-12-11"] == "Viernes: cierre de semana"  # tenía texto propio: se respeta
    assert vistas["2026-12-14"] == "Cerrar el día y planificar"
    sin_tocar = conn.execute("SELECT tocada FROM ticket_instances WHERE id = ?", (fs[1]["id"],)).fetchone()[0]
    assert sin_tocar == 0  # congelar el texto viejo no la marca como movida a mano


def test_en_seco_la_cuenta_del_contenido_es_la_misma_que_la_de_la_hora():
    conn = _conn()
    tid = _plantilla(conn)
    instancias.generar(conn, LUNES)
    cuenta = instancias.aplicar_plantilla(
        conn, tid, {"title": "Otro", "preferred_time": "17:00"}, desde="2026-12-10", por="owner", dry_run=True
    )
    assert len(cuenta["cambian"]) == 17  # del jueves 10 al viernes 1 de enero
    assert conn.execute("SELECT title FROM tickets WHERE id = ?", (tid,)).fetchone()[0] == "Cerrar el día"
