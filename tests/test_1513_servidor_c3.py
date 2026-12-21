"""#1513 (c3 de #1485): lo que la pantalla de Lienzo necesitaba del servidor, visto por su constructora el 10-dic.

(1) Cambiar los días de la semana de una plantilla «del día X en adelante» empieza el día X, no hoy: los días que
    se quitan siguen hasta X, y los que se añaden no aparecen antes de X.
(2) «Volver a lo de la plantilla» deja la ficha como si no se hubiera tocado (tocada=0 y sin texto propio), y así
    la pantalla quita el «era».
(3) Las fichas de una plantilla sin dueño salen en el calendario con sin_dueno («de quién la coja»), en el carril de
    quien la creó, como ya salían las tareas sueltas sin dueño (#1495).
"""

from datetime import date, timedelta

import pytest

from faros import agenda, db, instancias
from faros import service as s

HOY = date.today()


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def plantilla(conn, owner="alice", mascara="1111100", hora="17:15"):
    cur = conn.execute(
        "INSERT INTO tickets (title, description, owner, status, source, cadence_days, preferred_time, duration_min,"
        " tipo, dias_semana, created_by, created_at) VALUES ('Cerrar el día', 'repasar', ?, 'accepted', 'recurrente',"
        " 1, ?, 30, 'tarea', ?, 'bob', '2026-12-01T09:00:00')",
        (owner, hora, mascara),
    )
    conn.commit()
    return cur.lastrowid


def vivas(conn, tid, desde, hasta):
    """{fecha: estado} de las fichas que no están anuladas."""
    return {
        r["fecha"]: r["estado"]
        for r in conn.execute(
            "SELECT fecha, estado FROM ticket_instances WHERE template_id = ? AND fecha BETWEEN ? AND ?"
            " AND estado != 'anulada'",
            (tid, desde.isoformat(), hasta.isoformat()),
        )
    }


def proximo(dia_semana, desde):
    """El primer día con ese weekday (0 = lunes) a partir de `desde`, incluido."""
    return desde + timedelta(days=(dia_semana - desde.weekday()) % 7)


# --- (1) los días de la semana, del día X en adelante -----------------------------------------------------------


def test_quitar_dias_del_dia_x_en_adelante_deja_los_de_antes(conn):
    tid = plantilla(conn)  # de lunes a viernes
    instancias.generar(conn, HOY)
    x = proximo(0, HOY + timedelta(days=7))  # un lunes, a más de una semana
    martes_antes, martes_despues = proximo(1, HOY + timedelta(days=1)), proximo(1, x)
    assert martes_antes < x
    s.update_ticket(conn, "owner", tid, dias_semana="1010100", dias_desde=x.isoformat())
    v = vivas(conn, tid, HOY, HOY + timedelta(days=27))
    assert martes_antes.isoformat() in v, "un martes de antes del día X no se quita"
    assert martes_despues.isoformat() not in v, "un martes desde el día X sí se quita"


def test_anadir_un_dia_del_dia_x_en_adelante_no_lo_pone_antes(conn):
    tid = plantilla(conn)
    instancias.generar(conn, HOY)
    x = proximo(0, HOY + timedelta(days=7))
    sabado_antes, sabado_despues = proximo(5, HOY), proximo(5, x)
    assert sabado_antes < x
    s.update_ticket(conn, "owner", tid, dias_semana="1111110", dias_desde=x.isoformat())
    instancias.generar(conn, HOY)  # la vuelta siguiente del planificador tampoco lo pone
    v = vivas(conn, tid, HOY, HOY + timedelta(days=27))
    assert sabado_antes.isoformat() not in v, "un sábado de antes del día X no aparece"
    assert v.get(sabado_despues.isoformat()) == "pendiente", "un sábado desde el día X sí"


def test_sin_dias_desde_sigue_siendo_de_hoy_en_adelante(conn):
    tid = plantilla(conn)
    instancias.generar(conn, HOY)
    martes = proximo(1, HOY + timedelta(days=1))
    s.update_ticket(conn, "owner", tid, dias_semana="1010100")
    assert martes.isoformat() not in vivas(conn, tid, HOY, HOY + timedelta(days=27))


def test_dias_desde_sin_dias_semana_es_un_error(conn):
    tid = plantilla(conn)
    with pytest.raises(s.TicketError):
        s.update_ticket(conn, "owner", tid, dias_desde=HOY.isoformat(), title="otro")


# --- (2) volver a lo de la plantilla -----------------------------------------------------------------------------


def test_volver_a_lo_de_la_plantilla_deja_la_ficha_sin_tocar(conn):
    tid = plantilla(conn)
    instancias.generar(conn, HOY)
    dia = proximo(2, HOY + timedelta(days=1))  # un miércoles que viene
    f = conn.execute(
        "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha_plantilla = ?", (tid, dia.isoformat())
    ).fetchone()
    instancias.cambiar_dia(conn, f["id"], "alice", hoy=HOY, fecha=dia + timedelta(days=1), hora="18:00", titulo="x")
    assert conn.execute("SELECT tocada FROM ticket_instances WHERE id = ?", (f["id"],)).fetchone()[0] == 1
    # lo que manda la pantalla con «Volver a lo de la plantilla»
    instancias.cambiar_dia(
        conn,
        f["id"],
        "alice",
        hoy=HOY,
        fecha=dia,
        hora="17:15",
        duracion_min=30,
        titulo="Cerrar el día",
        descripcion="repasar",
        owner="alice",
    )
    r = conn.execute("SELECT * FROM ticket_instances WHERE id = ?", (f["id"],)).fetchone()
    assert r["tocada"] == 0 and r["fecha"] == dia.isoformat() and r["hora"] == "17:15"
    assert r["titulo"] is None and r["descripcion"] is None, "vuelve a heredar el texto de la plantilla"


def test_un_cambio_que_no_vuelve_del_todo_sigue_tocada(conn):
    tid = plantilla(conn)
    instancias.generar(conn, HOY)
    dia = proximo(2, HOY + timedelta(days=1))
    f = conn.execute(
        "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha_plantilla = ?", (tid, dia.isoformat())
    ).fetchone()
    instancias.cambiar_dia(conn, f["id"], "alice", hoy=HOY, fecha=dia, hora="18:00")
    assert conn.execute("SELECT tocada FROM ticket_instances WHERE id = ?", (f["id"],)).fetchone()[0] == 1


# --- (3) sin dueño -----------------------------------------------------------------------------------------------


def test_la_ficha_de_una_plantilla_sin_dueno_dice_de_quien_la_coja(conn):
    tid = plantilla(conn, owner=None)
    instancias.generar(conn, HOY)
    dia = proximo(2, HOY + timedelta(days=1))
    items = agenda.occurrences(conn, dia.isoformat(), dia.isoformat())["items"]
    (it,) = [i for i in items if i["ticket_id"] == tid]
    assert it["sin_dueno"] is True and it["owner"] == "bob", it
    con_dueno = plantilla(conn, owner="alice")
    instancias.generar(conn, HOY)
    (otra,) = [
        i for i in agenda.occurrences(conn, dia.isoformat(), dia.isoformat())["items"] if i["ticket_id"] == con_dueno
    ]
    assert not otra.get("sin_dueno") and otra["owner"] == "alice"
