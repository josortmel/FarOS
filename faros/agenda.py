"""Capa temporal del Tablero (T2.1): ocurrencias de tareas en un rango.

(Se llama agenda.py y no calendar.py: un módulo calendar.py sombrea al de la
librería estándar cuando mcp_server.py se lanza como script — medido 2-sep.)

Proyecta en [from, to] (fechas ISO, inclusivas):
  - kind=scheduled: tareas con scheduled_at (hora + duración, o all_day)
  - kind=due:       tareas con due_at sin scheduled_at (banda "sin hora")
  - kind=recurrence: recurrentes — #1512: una por FICHA del día (instancias), con su
                    fecha, hora y dueño de ese día. Ya no se proyectan: las fichas existen
                    4 semanas por delante, y la anulada no sale.
NUNCA incluye jobs agénticos: decisión 4 del dueño, tienen su calendario en Agentes.
Puro sobre la DB (solo lecturas). Carriles = agentes de la Casa.
"""

from __future__ import annotations

from datetime import date

from . import instancias, service
from .service import AGENTS, CLOSED_STATUSES, TicketError

MAX_RANGE_DAYS = 400


def _parse_date(s: str, name: str) -> date:
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        raise TicketError(f"{name} inválido: {s!r} (YYYY-MM-DD)")


def _end_time(start: str, duration_min: int | None) -> str | None:
    if not start or not duration_min:
        return None
    h, m = int(start[:2]), int(start[3:5])
    total = h * 60 + m + int(duration_min)
    return f"{min(total // 60, 23):02d}:{total % 60:02d}" if total < 24 * 60 else "23:59"


def _base(t: dict) -> dict:
    return {
        "ticket_id": t["id"],
        "plan_key": t.get("plan_key"),
        "title": t["title"],
        "owner": t.get("owner"),
        "project_id": t.get("project_id"),
        "status": t["status"],
        "priority": t.get("priority"),
        "due_state": t.get("due_state"),
        "last_change": t.get("last_change"),
        "cadence_days": t.get("cadence_days"),
        "preferred_time": t.get("preferred_time"),
        "all_day": bool(t.get("all_day")),
        "duration_min": t.get("duration_min"),
    }


def occurrences(conn, from_date, to_date, agent=None, project_id=None) -> dict:
    d_from, d_to = _parse_date(from_date, "from"), _parse_date(to_date, "to")
    if d_to < d_from:
        raise TicketError("to < from")
    if (d_to - d_from).days > MAX_RANGE_DAYS:
        raise TicketError(f"rango demasiado grande (> {MAX_RANGE_DAYS} días)")
    if agent is not None and agent not in AGENTS:
        raise TicketError(f"agente desconocido: {agent!r}")
    tickets = [
        t
        for t in service.list_tickets(conn, project_id=project_id, owner=agent, include_closed=True)
        if t.get("kind") == "manual"
    ]
    if agent is not None:
        # #1495: una tarea sin dueño (de quien la coja) va al carril de quien la creó; si no, no salía en ninguno
        # (una consulta que trae solo esas: recorrer list_tickets entero subía el calendario de un agente de 31 a 110 ms)
        sql = "SELECT * FROM tickets WHERE (owner IS NULL OR owner = '') AND created_by = ? AND kind = 'manual'"
        args = [agent]
        if project_id:
            sql += " AND project_id = ?"
            args.append(project_id)
        tickets += service._batch_enrich(conn, conn.execute(sql, args).fetchall())
    items = []
    for t in tickets:
        if t.get("cadence_days"):
            continue  # #1512: una recurrente se ve por sus fichas (abajo), no por la plantilla
        base = _base(t)
        if not t.get("owner"):
            base.update(owner=t.get("created_by"), sin_dueno=True)  # #1494 y #1308 de Pepe no salían
        if t.get("closed_at"):
            # Hecha/verificada/rechazada: se ve el DIA en que se cerro (el trabajo del
            # dia incluye lo terminado), en gris y sin operar (el motor da 409 igual).
            day = t["closed_at"][:10]
            if d_from.isoformat() <= day <= d_to.isoformat():
                sched = t.get("scheduled_at") or ""
                # v3.2 (T1.4, el dueño: «todas tienen hora al menos en la verificacion»):
                # una cerrada lleva hora si tiene CUALQUIERA conocida — la programada
                # del dia, si no la preferida (recurrente), si no la del cierre.
                if t.get("all_day"):
                    start = None  # finding #26 (Prima): «todo el día» no tiene hora, ni cerrada
                elif sched[:10] == day:
                    start = sched[11:16]
                else:
                    start = t.get("preferred_time") or (t["closed_at"][11:16] or None)
                items.append(
                    {
                        **base,
                        "kind": "closed",
                        "date": day,
                        "start": start,
                        "end": _end_time(start, t.get("duration_min")),
                        "ghost": False,
                        "occurrence_n": 0,
                        "closed_at": t["closed_at"],
                    }
                )
            continue
        if t.get("scheduled_at"):
            day = t["scheduled_at"][:10]
            if d_from.isoformat() <= day <= d_to.isoformat():
                start = None if t.get("all_day") else t["scheduled_at"][11:16]
                items.append(
                    {
                        **base,
                        "kind": "scheduled",
                        "date": day,
                        "start": start,
                        "end": _end_time(start, t.get("duration_min")),
                        "ghost": False,
                        "occurrence_n": 0,
                    }
                )
        elif t.get("due_at"):
            day = t["due_at"][:10]
            if d_from.isoformat() <= day <= d_to.isoformat():
                items.append(
                    {**base, "kind": "due", "date": day, "start": None, "end": None, "ghost": False, "occurrence_n": 0}
                )
    items += _ficha_items(conn, d_from, d_to, agent, project_id)
    items.sort(key=lambda x: (x["date"], x["start"] or "", x["ticket_id"]))
    from . import settings

    return {
        "from": d_from.isoformat(),
        "to": d_to.isoformat(),
        "lanes": sorted(AGENTS),
        "slots": settings.get(conn, "casa_slots"),
        "items": items,
    }


def _ficha_items(conn, d_from: date, d_to: date, agent=None, project_id=None) -> list[dict]:
    """#1512: las fichas del rango con la MISMA FORMA de item que tenía una recurrente (el timbre y la app la
    leen igual), más lo de la ficha: instance_id, estado, tocada, tipo y de dónde venía (hora y día de la
    plantilla, para pintar «era 17:15» o «era del lunes 7»). El dueño y el carril son los de ESE día."""
    out = []
    for f in instancias.fichas(conn, d_from, d_to, owner=agent, project_id=project_id):
        if f["plantilla_status"] in CLOSED_STATUSES and f["estado"] == "pendiente":
            continue  # serie cerrada: queda su historial, no lo que estaba por venir
        start = f["hora"]
        out.append(
            {
                "ticket_id": f["template_id"],
                "plan_key": f["plan_key"],
                "title": f["titulo"],
                "owner": f["owner"],
                "project_id": f["project_id"],
                "status": f["plantilla_status"],
                "priority": f["priority"],
                "due_state": None,
                "last_change": None,
                "cadence_days": f["cadence_days"],
                "preferred_time": f["hora_plantilla"],
                "all_day": False,
                "duration_min": f["duracion_min"],
                "kind": "recurrence",
                "date": f["fecha"],
                "start": start,
                "end": _end_time(start, f["duracion_min"]) if start else None,
                "ghost": False,
                "occurrence_n": 0,
                "instance_id": f["id"],
                "estado": f["estado"],
                "tocada": f["tocada"],
                "tipo": f["tipo"],
                "hora_plantilla": f["hora_plantilla"],
                "fecha_plantilla": f["fecha_plantilla"],
                "hecha_at": f["hecha_at"],  # #1534: para pintar «hecha tarde · a las 19:40» (Lienzo, c3)
                "autocompleta": bool(f["autocompleta"]),  # #1547: se completa sola al acabar su hora
                "hecha_por": f["hecha_por"],  # #1547 (c3, Lienzo): «hecha sola» = hecha_por «faros» con autocompleta
            }
        )
        if not f["owner"]:
            # #1513: como una tarea suelta sin dueño (#1495): en el carril de quien la creó, «de quién la coja».
            out[-1].update(owner=f["created_by"], sin_dueno=True)
    return out


# ------------------------------------------------------------------ operaciones (T2.2)


def schedule_ticket(conn, agent, ticket_id, scheduled_at=None, duration_min=None, all_day=None, note="") -> dict:
    """Mover de día/hora, estirar duración, marcar todo el día. History legible."""
    t = service._get(conn, ticket_id)
    if t["closed_at"] is not None:
        raise TicketError(f"ticket #{ticket_id} está cerrado ({t['status']}) — no se reprograma")
    if t["kind"] != "manual":
        raise TicketError("las agénticas no se programan desde el Tablero (decisión 4)")
    fields = {}
    if scheduled_at is not None:
        fields["scheduled_at"] = scheduled_at or ""
    if duration_min is not None:
        fields["duration_min"] = duration_min or ""
    if all_day is not None:
        fields["all_day"] = all_day
    if not fields:
        raise TicketError("schedule: nada que cambiar (scheduled_at, duration_min, all_day)")
    before = f"{t['scheduled_at'] or 'sin programar'}" + (f" ({t['duration_min']} min)" if t["duration_min"] else "")
    res = service.update_ticket(conn, agent, ticket_id, **fields)
    after = f"{res['scheduled_at'] or 'sin programar'}" + (
        f" ({res['duration_min']} min)" if res["duration_min"] else ""
    )
    service._append_history(
        conn,
        ticket_id,
        res["status"],
        res["status"],
        agent,
        f"programada: {before} → {after}" + (f" — {note}" if note else ""),
    )
    conn.commit()
    return service._as_dict(conn, service._get(conn, ticket_id))


def shift_next_occurrence(conn, agent, ticket_id, new_date, note="") -> dict:
    """Mueve SOLO la próxima ocurrencia de una recurrente (la cadencia no cambia)."""
    t = service._get(conn, ticket_id)
    if not t["cadence_days"]:
        raise TicketError(f"ticket #{ticket_id} no es recurrente")
    if t["closed_at"] is not None:
        raise TicketError(f"ticket #{ticket_id} está cerrado")
    if new_date in (None, ""):
        target = ""
    else:
        target = _parse_date(new_date, "date")
        if target < date.today():
            raise TicketError(f"la próxima ocurrencia no puede ir al pasado ({target.isoformat()})")
        target = target.isoformat()
    before = service._as_dict(conn, t)["next_due"]
    res = service.update_ticket(conn, agent, ticket_id, next_due_override=target)
    service._append_history(
        conn,
        ticket_id,
        res["status"],
        res["status"],
        agent,
        f"próxima ocurrencia: {before} → {res['next_due']} (cadencia {t['cadence_days']} días intacta)"
        + (f" — {note}" if note else ""),
    )
    conn.commit()
    return service._as_dict(conn, service._get(conn, ticket_id))
