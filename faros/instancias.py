"""#1505 (c1 de #1485, encargo de Pepe del 3-dic): una tarea que se repite es una PLANTILLA (la fila de tickets) y
cada día tiene su FICHA (ticket_instances). Mover, completar o cambiar una ficha toca solo ese día; cambiar la
plantilla se hace desde una fecha y respeta lo que se tocó a mano.

Reglas decididas (las pruebas están en tests/test_1505_fichas_por_dia.py):
- Se generan 4 semanas por delante (Pepe, 3-dic). Las diarias (cadencia 1) son de lunes a viernes; una plantilla
  con dias_semana (máscara L-D, «1010100») sale solo esos días; las semanales y quincenales, desde su ancla fija
  (serie_desde), que no se mueve aunque cambie last_done_at.
- Un día pendiente que pasa queda NO CUMPLIDO en su día y no se arrastra (Pepe, 3-dic). Las franjas no tienen
  estado: el cierre del día no las toca.
- Una ficha se puede completar antes de su día, y una no cumplida se pasa a mano a hecha con su hora real (Pepe,
  7-dic 09:31). Se puede mover a otro día, también una no cumplida, que vuelve a pendiente (Pepe, 7-dic 12:45).
- «Quitar este día» ANULA la ficha: si se borrara, el generador la volvería a crear (Hilo y Lienzo, 7-dic).
- Cambiar la plantilla lleva fecha de inicio: cambian las fichas pendientes y no tocadas desde esa fecha; las de
  antes y las tocadas conservan su texto (el historial no se reescribe). Dejar de repetirla pone la fecha de fin
  y anula lo pendiente desde ese día.
"""

import json
import math
from datetime import date, datetime, timedelta

CERRADOS = ("verified", "rejected", "expired")  # = service.CLOSED_STATUSES, sin importarlo (ciclo con db)
DIAS = 28  # 4 semanas
CAMPOS_DIA = ("fecha", "hora", "duracion_min", "owner", "titulo", "descripcion", "criterio")
# lo que se puede cambiar de una plantilla → la columna de la ficha que lo lleva (None = se hereda en la vista)
CAMPOS_PLANTILLA = {
    "preferred_time": "hora",
    "duration_min": "duracion_min",
    "owner": "owner",
    "title": "titulo",
    "description": "descripcion",
    "verify_criteria": "criterio",
}
CONTENIDO = ("title", "description", "verify_criteria")


class FichaError(ValueError):
    """Lo que no se puede hacer con una ficha (completar una anulada, mover una hecha…)."""


def _d(x) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _laborable(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def ancla(t: dict, hoy: date) -> str:
    """El primer día de la serie, como service.next_due_date pero sin override y con «hoy» explícito."""
    cad = int(t["cadence_days"])
    wd = t.get("weekday")
    last = _d(t["last_done_at"]) if t.get("last_done_at") else None
    if wd is not None and cad % 7 == 0:
        base = last + timedelta(days=1) if last else hoy
        nxt = base + timedelta(days=(int(wd) - base.weekday()) % 7)
        return (nxt + timedelta(weeks=cad // 7 - 1)).isoformat()
    nxt = last + timedelta(days=cad) if last else hoy
    # 21-dic: con máscara (dias_semana) no se salta al lunes: fechas_de_plantilla ya filtra por la máscara, y una que
    # tiene el sábado o el domingo perdía las fichas de su primer fin de semana.
    return (_laborable(nxt) if cad == 1 and not t.get("dias_semana") else nxt).isoformat()


def fechas_de_plantilla(t: dict, desde: date, hasta: date) -> list[date]:
    """Los días en [desde, hasta] que le tocan a la plantilla t."""
    cad = int(t.get("cadence_days") or 0)
    if cad <= 0:
        return []
    ini, fin = desde, hasta
    if t.get("serie_desde"):
        ini = max(ini, _d(t["serie_desde"]))
    if t.get("serie_hasta"):
        fin = min(fin, _d(t["serie_hasta"]))
    if t.get("expires_at"):
        fin = min(fin, _d(t["expires_at"]))
    if ini > fin:
        return []
    dias = [ini + timedelta(days=i) for i in range((fin - ini).days + 1)]
    mascara = t.get("dias_semana")
    if mascara:
        return [d for d in dias if mascara[d.weekday()] == "1"]
    if cad == 1:
        return [d for d in dias if d.weekday() < 5]
    a = _d(t["serie_desde"]) if t.get("serie_desde") else ini
    k = max(0, math.ceil((ini - a).days / cad))
    out, d = [], a + timedelta(days=k * cad)
    while d <= fin:
        out.append(d)
        d += timedelta(days=cad)
    return out


def _vivas(conn):
    # #1512: solo las manuales. Las agénticas tienen su calendario en Agentes (decisión 4).
    return conn.execute(
        "SELECT * FROM tickets WHERE cadence_days > 0 AND kind = 'manual' AND status NOT IN (%s)"
        % ",".join("?" * len(CERRADOS)),
        CERRADOS,
    ).fetchall()


def _hist(conn, iid: int, accion: str, por: str, antes=None, despues=None, at: str | None = None) -> None:
    conn.execute(
        "INSERT INTO ticket_instance_history (instance_id, accion, antes, despues, por, at) VALUES (?,?,?,?,?,?)",
        (
            iid,
            accion,
            json.dumps(antes, ensure_ascii=False) if antes is not None else None,
            json.dumps(despues, ensure_ascii=False) if despues is not None else None,
            por,
            at or _ahora(),
        ),
    )


def generar(conn, hoy: date, dias: int = DIAS) -> int:
    """Crea las fichas que falten de hoy a hoy+dias-1 para cada plantilla viva. Idempotente. Devuelve cuántas."""
    hoy = _d(hoy)
    hasta = hoy + timedelta(days=dias - 1)
    ahora = _ahora()
    n = 0
    movidas = []
    for row in _vivas(conn):
        t = dict(row)
        if not t.get("serie_desde"):
            t["serie_desde"] = ancla(t, hoy)
            conn.execute("UPDATE tickets SET serie_desde = ? WHERE id = ?", (t["serie_desde"], t["id"]))
        # #1512: una «próxima» movida antes de las fichas (next_due_override) va a su ficha. Si no, al pasar la casa
        # a fichas se perdería cada «esta semana, otro día» (#21 el 9-dic). La migración 21 ya ancla las series,
        # así que no se mira si se ancla ahora, sino si ya hay una ficha en ese día (idempotente).
        if t.get("next_due_override") and _d(t["next_due_override"]) >= hoy:
            movidas.append((t["id"], _d(t["next_due_override"]).isoformat()))
        for d in fechas_de_plantilla(t, hoy, hasta):
            cur = conn.execute(
                "INSERT OR IGNORE INTO ticket_instances (template_id, fecha_plantilla, fecha, hora, duracion_min,"
                " owner, creada_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    t["id"],
                    d.isoformat(),
                    d.isoformat(),
                    t.get("preferred_time"),
                    t.get("duration_min"),
                    t.get("owner"),
                    ahora,
                ),
            )
            n += cur.rowcount
    conn.commit()
    for tid, fecha in movidas:
        ya = conn.execute(
            "SELECT 1 FROM ticket_instances WHERE template_id = ? AND fecha = ? AND estado != 'anulada'", (tid, fecha)
        ).fetchone()
        if not ya:
            mover_proxima(conn, tid, fecha, "faros", hoy)
    return n


def cerrar_dias(conn, hoy: date) -> int:
    """Las fichas PENDIENTES de días anteriores a hoy pasan a no_cumplida. Las franjas no tienen estado."""
    hoy = _d(hoy).isoformat()
    ids = [
        r[0]
        for r in conn.execute(
            "SELECT i.id FROM ticket_instances i JOIN tickets t ON t.id = i.template_id"
            " WHERE i.estado = 'pendiente' AND i.fecha < ? AND t.tipo = 'tarea' AND t.autocompleta = 0",
            (hoy,),
        )
    ]
    ahora = _ahora()
    for iid in ids:
        conn.execute(
            "UPDATE ticket_instances SET estado = 'no_cumplida', cambiada_at = ?, cambiada_por = 'faros' WHERE id = ?",
            (ahora, iid),
        )
        _hist(conn, iid, "cerrar", "faros", {"estado": "pendiente"}, {"estado": "no_cumplida"}, ahora)
    conn.commit()
    return len(ids)


def _ficha(conn, iid: int):
    r = conn.execute(
        "SELECT i.*, t.tipo FROM ticket_instances i JOIN tickets t ON t.id = i.template_id WHERE i.id = ?", (iid,)
    ).fetchone()
    if r is None:
        raise FichaError(f"no existe la ficha {iid}")
    return r


def completar(conn, iid: int, por: str, ahora: str | None = None, evidencia: str | None = None) -> None:
    """Hecha: desde pendiente (también antes de su día) o desde no_cumplida (a mano, tarde)."""
    f = _ficha(conn, iid)
    if f["tipo"] == "franja":
        raise FichaError("una franja no se marca como hecha")
    if f["estado"] not in ("pendiente", "no_cumplida"):
        raise FichaError(f"la ficha está {f['estado']}: no se puede marcar como hecha")
    at = ahora or _ahora()
    conn.execute(
        "UPDATE ticket_instances SET estado = 'hecha', hecha_at = ?, hecha_por = ?, evidencia = ?,"
        " cambiada_at = ?, cambiada_por = ? WHERE id = ?",
        (at, por, evidencia, at, por, iid),
    )
    _hist(conn, iid, "completar", por, {"estado": f["estado"]}, {"estado": "hecha", "evidencia": evidencia}, at)
    conn.commit()


def _fin(fecha, hora, duracion_min) -> datetime:
    """Cuándo acaba el rato de una ficha: fecha + hora + duración; sin hora, al acabar el día."""
    dia = _d(fecha)
    if hora:
        h, m = map(int, str(hora)[:5].split(":"))
        return datetime(dia.year, dia.month, dia.day, h, m) + timedelta(minutes=int(duracion_min or 0))
    return datetime(dia.year, dia.month, dia.day) + timedelta(days=1)


def _hecha_sola(f) -> bool:
    """#1558: hecha por el planificador (#1547), no por una persona. Se toca como una pendiente; la hecha a mano
    es historial."""
    return f["estado"] == "hecha" and f["hecha_por"] == "faros"


def _recolocar_hecha_sola(conn, iid: int, ahora: datetime) -> dict:
    """#1558: una hecha sola a la que le cambian el rato. Si el rato nuevo no ha acabado, vuelve a pendiente (se
    marcará sola al acabar); si ya acabó, sigue hecha sola con hecha_at = el fin del rato nuevo."""
    f = conn.execute("SELECT fecha, hora, duracion_min FROM ticket_instances WHERE id = ?", (iid,)).fetchone()
    fin = _fin(f["fecha"], f["hora"], f["duracion_min"])
    if fin > ahora:
        conn.execute(
            "UPDATE ticket_instances SET estado = 'pendiente', hecha_at = NULL, hecha_por = NULL, evidencia = NULL"
            " WHERE id = ?",
            (iid,),
        )
        return {"estado": "pendiente"}
    hecha_at = fin.isoformat(timespec="seconds")
    conn.execute("UPDATE ticket_instances SET hecha_at = ? WHERE id = ?", (hecha_at, iid))
    return {"hecha_at": hecha_at}


def cambiar_dia(conn, iid: int, por: str, hoy: date | None = None, ahora: datetime | None = None, **campos) -> None:
    """Cambia SOLO este día (fecha, hora, duracion_min, owner, titulo, descripcion, criterio). La ficha queda
    tocada. Una no cumplida que se lleva a hoy o después vuelve a pendiente. #1558: una hecha SOLA también se
    cambia (y se recoloca, ver _recolocar_hecha_sola); una hecha a mano no."""
    malos = set(campos) - set(CAMPOS_DIA)
    if malos:
        raise FichaError(f"campos que no son de un día: {sorted(malos)}")
    campos = {k: v for k, v in campos.items() if v is not None}
    if not campos:
        return
    f = _ficha(conn, iid)
    if f["estado"] == "anulada" or (f["estado"] == "hecha" and not _hecha_sola(f)):
        raise FichaError(f"la ficha está {f['estado']}{' a mano' if f['estado'] == 'hecha' else ''}: no se cambia")
    hoy = _d(hoy or date.today())
    antes = {k: f[k] for k in campos}
    sets = dict(campos)
    if "fecha" in campos:
        sets["fecha"] = _d(campos["fecha"]).isoformat()
        if f["estado"] == "no_cumplida" and _d(campos["fecha"]) >= hoy:
            sets["estado"] = "pendiente"
            antes["estado"] = f["estado"]
    at = _ahora()
    sets.update(tocada=1, cambiada_at=at, cambiada_por=por)
    conn.execute(
        "UPDATE ticket_instances SET " + ", ".join(f"{k} = ?" for k in sets) + " WHERE id = ?",
        (*sets.values(), iid),
    )
    despues = {k: sets[k] for k in antes}
    if _hecha_sola(f):
        antes.update(estado=f["estado"], hecha_at=f["hecha_at"])
        despues.update(_recolocar_hecha_sola(conn, iid, ahora or datetime.now()))
    _hist(conn, iid, "cambiar_dia", por, antes, despues, at)
    _sin_tocar_si_es_la_plantilla(conn, iid)
    conn.commit()


def _sin_tocar_si_es_la_plantilla(conn, iid: int) -> None:
    """#1513: «Volver a lo de la plantilla» manda los valores de la plantilla. Si la ficha queda igual que ella (su
    día, su hora, su duración, su dueño y su texto), deja de estar tocada y vuelve a heredar el texto: así la
    pantalla quita el «era» y «del día X en adelante» la vuelve a cambiar."""
    r = conn.execute(
        "SELECT i.*, t.preferred_time AS p_hora, t.duration_min AS p_dur, t.owner AS p_owner, t.title AS p_titulo,"
        " t.description AS p_desc, t.verify_criteria AS p_crit FROM ticket_instances i"
        " JOIN tickets t ON t.id = i.template_id WHERE i.id = ?",
        (iid,),
    ).fetchone()
    igual = (
        r["fecha"] == r["fecha_plantilla"]
        and r["hora"] == r["p_hora"]
        and r["duracion_min"] == r["p_dur"]
        and r["owner"] == r["p_owner"]
        and r["titulo"] in (None, r["p_titulo"])
        and r["descripcion"] in (None, r["p_desc"])
        and r["criterio"] in (None, r["p_crit"])
    )
    if igual and r["tocada"]:
        conn.execute(
            "UPDATE ticket_instances SET tocada = 0, titulo = NULL, descripcion = NULL, criterio = NULL WHERE id = ?",
            (iid,),
        )


def desmarcar(conn, iid: int, por: str, ahora: datetime | None = None) -> None:
    """#1558, «No la hice»: una hecha SOLA vuelve a pendiente si su rato no ha acabado, y a no cumplida si ya
    acabó (pendiente, el planificador la volvería a marcar hecha en la vuelta siguiente). Una hecha a mano es
    historial y no se desmarca."""
    f = _ficha(conn, iid)
    if f["estado"] != "hecha":
        raise FichaError(f"la ficha está {f['estado']}: no hay nada que desmarcar")
    if not _hecha_sola(f):
        raise FichaError("la ficha está hecha a mano: es historial y no se desmarca")
    ahora = ahora or datetime.now()
    estado = "pendiente" if _fin(f["fecha"], f["hora"], f["duracion_min"]) > ahora else "no_cumplida"
    at = _ahora()
    conn.execute(
        "UPDATE ticket_instances SET estado = ?, hecha_at = NULL, hecha_por = NULL, evidencia = NULL,"
        " cambiada_at = ?, cambiada_por = ? WHERE id = ?",
        (estado, at, por, iid),
    )
    _hist(conn, iid, "desmarcar", por, {"estado": "hecha", "hecha_at": f["hecha_at"]}, {"estado": estado}, at)
    conn.commit()


def anular(conn, iid: int, por: str) -> None:
    """«Quitar este día»: la ficha queda anulada (no se borra: el generador no la vuelve a crear)."""
    f = _ficha(conn, iid)
    if f["estado"] in ("hecha", "anulada"):
        raise FichaError(f"la ficha está {f['estado']}: no se anula")
    at = _ahora()
    conn.execute(
        "UPDATE ticket_instances SET estado = 'anulada', cambiada_at = ?, cambiada_por = ? WHERE id = ?",
        (at, por, iid),
    )
    _hist(conn, iid, "anular", por, {"estado": f["estado"]}, {"estado": "anulada"}, at)
    conn.commit()


def _desde_en_adelante(conn, tid: int, desde: str):
    return conn.execute(
        "SELECT * FROM ticket_instances WHERE template_id = ? AND fecha >= ? ORDER BY fecha, id", (tid, desde)
    ).fetchall()


def _cuenta(conn, tid: int, desde: str) -> dict:
    cambian, se_quedan = [], []
    for f in _desde_en_adelante(conn, tid, desde):
        if f["estado"] != "pendiente" and not _hecha_sola(f):  # #1558: la hecha sola cambia como una pendiente
            se_quedan.append({"id": f["id"], "fecha": f["fecha"], "motivo": f["estado"]})
        elif f["tocada"]:
            se_quedan.append({"id": f["id"], "fecha": f["fecha"], "motivo": "tocada"})
        else:
            cambian.append({"id": f["id"], "fecha": f["fecha"]})
    return {"cambian": cambian, "se_quedan": se_quedan}


def propagar(conn, antes, cambios: dict, desde, por: str, at: str | None = None, ahora: datetime | None = None) -> dict:
    """Lleva a las fichas un cambio de la plantilla que YA está hecho en tickets (antes = la fila de antes):
    las pendientes y no tocadas desde `desde` cambian; las demás congelan el texto que heredaban, para que el
    historial no se reescriba. Sin commit: lo hace quien llama. Devuelve la cuenta."""
    cambios = {k: v for k, v in cambios.items() if k in CAMPOS_PLANTILLA and v != antes[k]}
    desde = _d(desde).isoformat()
    tid = antes["id"]
    cuenta = _cuenta(conn, tid, desde)
    if not cambios:
        return cuenta
    at = at or _ahora()
    ids_cambian = {c["id"] for c in cuenta["cambian"]}
    for k in CONTENIDO:
        if k not in cambios:
            continue
        col = CAMPOS_PLANTILLA[k]
        for f in conn.execute(f"SELECT id FROM ticket_instances WHERE template_id = ? AND {col} IS NULL", (tid,)):
            if f["id"] not in ids_cambian:
                conn.execute(f"UPDATE ticket_instances SET {col} = ? WHERE id = ?", (antes[k], f["id"]))
    copiar = {CAMPOS_PLANTILLA[k]: v for k, v in cambios.items() if k not in CONTENIDO}
    rato = {"hora", "duracion_min"} & set(copiar)
    for c in cuenta["cambian"]:
        sola = _hecha_sola(conn.execute("SELECT * FROM ticket_instances WHERE id = ?", (c["id"],)).fetchone())
        if copiar:
            conn.execute(
                "UPDATE ticket_instances SET " + ", ".join(f"{k} = ?" for k in copiar) + " WHERE id = ?",
                (*copiar.values(), c["id"]),
            )
        despues = {"desde": desde, **cambios}
        if sola and rato:
            despues.update(_recolocar_hecha_sola(conn, c["id"], ahora or datetime.now()))
        _hist(conn, c["id"], "plantilla", por, None, despues, at)
    return cuenta


def aplicar_plantilla(
    conn, tid: int, cambios: dict, desde, por: str, dry_run: bool = False, ahora: datetime | None = None
) -> dict:
    """«Del día X en adelante»: cambia la plantilla y las fichas PENDIENTES y NO TOCADAS desde X. Devuelve la cuenta
    {cambian: [{id, fecha}], se_quedan: [{id, fecha, motivo}]}. En seco no cambia nada."""
    malos = set(cambios) - set(CAMPOS_PLANTILLA)
    if malos:
        raise FichaError(f"campos que no son de la plantilla: {sorted(malos)}")
    desde = _d(desde).isoformat()
    t = conn.execute("SELECT * FROM tickets WHERE id = ?", (tid,)).fetchone()
    if t is None:
        raise FichaError(f"no existe la plantilla {tid}")
    if dry_run:
        return _cuenta(conn, tid, desde)
    at = _ahora()
    for k in CONTENIDO:
        if k in cambios:
            conn.execute(
                "INSERT INTO ticket_edits (ticket_id, field, antes, despues, changed_by, changed_at)"
                " VALUES (?,?,?,?,?,?)",
                (tid, k, t[k], cambios[k], por, at),
            )
    conn.execute(
        "UPDATE tickets SET " + ", ".join(f"{k} = ?" for k in cambios) + " WHERE id = ?", (*cambios.values(), tid)
    )
    cuenta = propagar(conn, t, cambios, desde, por, at, ahora=ahora)
    conn.commit()
    return cuenta


def ajustar_dias(conn, tid: int, por: str, hoy, desde=None, antes: dict | None = None) -> dict:
    """#1512: la plantilla acaba de cambiar de días (dias_semana). Desde `desde` (#1513: el día de la ficha abierta;
    si no, hoy) las fichas pendientes y no tocadas que caen en un día que ya no toca se anulan, y se generan las que
    falten. Las tocadas a mano se quedan. Con `antes` (la plantilla como estaba), los días que se AÑADEN entre hoy
    y `desde` quedan anulados: así el generador no los crea, y antes del día X todo sigue como estaba."""
    hoy = _d(hoy)
    desde = max(_d(desde), hoy) if desde else hoy
    t = conn.execute("SELECT * FROM tickets WHERE id = ?", (tid,)).fetchone()
    mascara = (t["dias_semana"] if t else None) or ""
    anuladas = 0
    if len(mascara) == 7:
        for f in conn.execute(
            "SELECT id, fecha FROM ticket_instances WHERE template_id = ? AND fecha >= ? AND estado = 'pendiente'"
            " AND tocada = 0",
            (tid, desde.isoformat()),
        ).fetchall():
            if mascara[_d(f["fecha"]).weekday()] != "1":
                anular(conn, f["id"], por)
                anuladas += 1
    if t is not None and antes is not None and desde > hoy:
        hasta = desde - timedelta(days=1)
        ya = set(fechas_de_plantilla(dict(antes), hoy, hasta))
        at = _ahora()
        for d in fechas_de_plantilla(dict(t), hoy, hasta):
            if d not in ya:
                conn.execute(
                    "INSERT OR IGNORE INTO ticket_instances (template_id, fecha_plantilla, fecha, hora, duracion_min,"
                    " owner, estado, creada_at, cambiada_at, cambiada_por) VALUES (?, ?, ?, ?, ?, ?, 'anulada', ?, ?, ?)",
                    (
                        tid,
                        d.isoformat(),
                        d.isoformat(),
                        t["preferred_time"],
                        t["duration_min"],
                        t["owner"],
                        at,
                        at,
                        por,
                    ),
                )
        conn.commit()
    return {"anuladas": anuladas, "generadas": generar(conn, hoy)}


def completar_por_plantilla(conn, tid: int, por: str, hoy, evidencia: str | None = None) -> int | None:
    """El «complete» de siempre sobre la plantilla (#1512): marca hecha la ficha pendiente de hoy o, si no hay,
    la siguiente pendiente dentro de su cadencia (hecha antes de su día). Las de días pasados no: pasar una no
    cumplida a hecha es a mano, sobre esa ficha. Devuelve el id de la ficha, o None si no había ninguna."""
    hoy = _d(hoy)
    t = conn.execute("SELECT cadence_days, tipo FROM tickets WHERE id = ?", (tid,)).fetchone()
    if t is None or t["tipo"] != "tarea":
        return None
    r = conn.execute(
        "SELECT id FROM ticket_instances WHERE template_id = ? AND estado = 'pendiente' AND fecha >= ? AND fecha < ?"
        " ORDER BY fecha, hora, id LIMIT 1",
        (tid, hoy.isoformat(), (hoy + timedelta(days=max(1, int(t["cadence_days"] or 1)))).isoformat()),
    ).fetchone()
    if r is None:
        return None
    completar(conn, r["id"], por, evidencia=evidencia)
    return r["id"]


def mover_proxima(conn, tid: int, nueva, por: str, hoy) -> int | None:
    """«Mover la próxima» de siempre (next_due_override, shift_next_occurrence): mueve la primera ficha pendiente
    de hoy en adelante al día nuevo. Solo esa: la serie no se mueve (#376). Devuelve su id o None."""
    hoy = _d(hoy)
    r = conn.execute(
        "SELECT id FROM ticket_instances WHERE template_id = ? AND estado = 'pendiente' AND fecha >= ?"
        " ORDER BY fecha, hora, id LIMIT 1",
        (tid, hoy.isoformat()),
    ).fetchone()
    if r is None:
        return None
    cambiar_dia(conn, r["id"], por, hoy=hoy, fecha=_d(nueva))
    return r["id"]


def terminar_plantilla(conn, tid: int, desde, por: str, dry_run: bool = False) -> dict:
    """«Dejar de repetirla del día X en adelante» (y «Borrar la franja»): la serie acaba el día antes de X y las
    fichas pendientes desde X se anulan. Las hechas y las no cumplidas se quedan. Devuelve {se_anulan: [...]}"""
    desde_d = _d(desde)
    se_anulan = [
        {"id": f["id"], "fecha": f["fecha"]}
        for f in _desde_en_adelante(conn, tid, desde_d.isoformat())
        if f["estado"] == "pendiente"
    ]
    if dry_run:
        return {"se_anulan": se_anulan}
    at = _ahora()
    conn.execute("UPDATE tickets SET serie_hasta = ? WHERE id = ?", ((desde_d - timedelta(days=1)).isoformat(), tid))
    for f in se_anulan:
        conn.execute(
            "UPDATE ticket_instances SET estado = 'anulada', cambiada_at = ?, cambiada_por = ? WHERE id = ?",
            (at, por, f["id"]),
        )
        _hist(conn, f["id"], "terminar", por, {"estado": "pendiente"}, {"estado": "anulada"}, at)
    conn.commit()
    return {"se_anulan": se_anulan}


_SELECT = (
    "SELECT i.*, t.tipo, t.preferred_time AS hora_plantilla, COALESCE(i.titulo, t.title) AS titulo_v,"
    " COALESCE(i.descripcion, t.description) AS descripcion_v, COALESCE(i.criterio, t.verify_criteria)"
    " AS criterio_v, t.status AS plantilla_status, t.priority, t.project_id, t.plan_key, t.cadence_days, t.created_by, t.autocompleta"
    " FROM ticket_instances i JOIN tickets t ON t.id = i.template_id"
)


def _resuelta(r) -> dict:
    d = dict(r)
    d["titulo"], d["descripcion"], d["criterio"] = d.pop("titulo_v"), d.pop("descripcion_v"), d.pop("criterio_v")
    return d


def fichas(conn, desde, hasta, owner: str | None = None, project_id: int | None = None) -> list[dict]:
    """Las fichas visibles (no anuladas) entre dos fechas, con el contenido ya resuelto (el suyo o el de la
    plantilla) y la hora de la plantilla para pintar «era 17:15»."""
    q = _SELECT + " WHERE i.fecha BETWEEN ? AND ? AND i.estado != 'anulada'"
    args = [_d(desde).isoformat(), _d(hasta).isoformat()]
    if owner:
        q += " AND i.owner = ?"
        args.append(owner)
    if project_id is not None:
        q += " AND t.project_id = ?"
        args.append(project_id)
    return [_resuelta(r) for r in conn.execute(q + " ORDER BY i.fecha, i.hora, i.id", args)]


def una(conn, iid: int) -> dict:
    """Una ficha, resuelta como en fichas() (también si está anulada)."""
    r = conn.execute(_SELECT + " WHERE i.id = ?", (iid,)).fetchone()
    if r is None:
        raise FichaError(f"no existe la ficha {iid}")
    return _resuelta(r)


def autocompletar(conn, ahora: datetime | None = None) -> int:
    """#1547 (Pepe, 10-dic): las fichas PENDIENTES de una plantilla que se completa sola pasan a hecha cuando acaba
    su rato (fecha + hora + duración; sin hora, al acabar el día), sin verificación. hecha_at es la hora en que
    acabó, no la de la vuelta que lo ve (si el ordenador estuvo apagado, sigue diciendo cuándo fue). Devuelve
    cuántas."""
    ahora = ahora or datetime.now()
    n = 0
    for f in conn.execute(
        "SELECT i.id, i.fecha, i.hora, i.duracion_min FROM ticket_instances i JOIN tickets t ON t.id = i.template_id"
        " WHERE i.estado = 'pendiente' AND t.autocompleta = 1 AND t.tipo = 'tarea' AND i.fecha <= ?",
        (ahora.date().isoformat(),),
    ).fetchall():
        fin = _fin(f["fecha"], f["hora"], f["duracion_min"])
        if fin > ahora:
            continue
        hecha_at = fin.isoformat(timespec="seconds")
        conn.execute(
            "UPDATE ticket_instances SET estado = 'hecha', hecha_at = ?, hecha_por = 'faros',"
            " evidencia = 'se completa sola al acabar su hora' WHERE id = ? AND estado = 'pendiente'",
            (hecha_at, f["id"]),
        )
        _hist(conn, f["id"], "autocompletar", "faros", {"estado": "pendiente"}, {"estado": "hecha"}, _ahora())
        n += 1
    conn.commit()
    return n


def tick(conn, hoy, ahora: datetime | None = None) -> dict:
    """#1512: lo que hace el planificador cada vuelta (cada hora y al arrancar): generar las 4 semanas y cerrar
    los días pasados. Las dos cosas son idempotentes, así que repetirlo el mismo día no hace nada. #1547: también las
    que se completan solas; cerrar_dias no las toca, así que una de ayer con el ordenador apagado sale hecha (a su
    hora) y nunca no cumplida."""
    generadas = generar(conn, hoy)
    hechas = autocompletar(conn, ahora)
    return {"generadas": generadas, "autocompletadas": hechas, "cerradas": cerrar_dias(conn, hoy)}
