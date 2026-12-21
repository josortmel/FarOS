"""#1539 (10-dic, lo vio Prima): un job «once» que ya había corrido alguna vez no volvía a disparar aunque se le cambiara
run_at («if last_run is not None: continue  # ya se lanzó»), y get_job enseñaba una next_fire que nunca llegaba.
Regla única para los dos: un «once» ya se lanzó si tiene un run que EMPEZÓ en su run_at o después."""

import json
from datetime import datetime, timedelta

import pytest

from faros import db, scheduler
from faros import service as s
from faros.scheduler import due_jobs


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def _once(conn, run_at):
    t = s.propose_ticket(
        conn,
        "owner",
        "t",
        kind="agentic",
        verification_level="auto",
        auto_accept=True,
        job={"prompt": "x", "model": "haiku", "schedule": {"type": "once", "run_at": run_at}},
    )
    return t["ticket"]["job"]["id"]


def _run_que_empezo(conn, job_id, cuando):
    r = s.create_run(conn, job_id)
    conn.execute("UPDATE runs SET started_at=?, status='ok' WHERE id=?", (cuando, r["id"]))
    conn.commit()


def _mover(conn, job_id, run_at):
    conn.execute(
        "UPDATE agent_jobs SET schedule=? WHERE id=?", (json.dumps({"type": "once", "run_at": run_at}), job_id)
    )
    conn.commit()


def test_un_once_corrido_y_movido_a_despues_vuelve_a_disparar(conn):
    """El caso de Prima: el job 32 corrió, se le cambió run_at y no disparó ni a las 13:00 ni a las 14:15."""
    jid = _once(conn, "2026-12-09T19:00:00")
    _run_que_empezo(conn, jid, "2026-12-09T19:00:05")
    _mover(conn, jid, "2026-12-10T13:00:00")
    assert [j["id"] for j in due_jobs(conn, datetime(2026, 12, 10, 13, 1))] == [jid]


def test_un_once_que_ya_corrio_en_su_hora_no_repite(conn):
    jid = _once(conn, "2026-12-10T13:00:00")
    _run_que_empezo(conn, jid, "2026-12-10T13:00:04")
    assert due_jobs(conn, datetime(2026, 12, 10, 13, 5)) == []
    assert scheduler.once_lanzado(conn, jid, datetime(2026, 12, 10, 13, 0))


def test_get_job_dice_lo_mismo_que_el_que_dispara(conn):
    """next_fire de get_job y due_jobs salen de la misma regla: si va a disparar, se ve; si no, no."""
    ahora = datetime.now().replace(microsecond=0)
    hace_un_rato = (ahora - timedelta(minutes=5)).isoformat(timespec="seconds")
    jid = _once(conn, hace_un_rato)
    _run_que_empezo(conn, jid, (ahora - timedelta(days=1)).isoformat(timespec="seconds"))  # corrió AYER, no en su hora
    assert [j["id"] for j in due_jobs(conn, ahora)] == [jid]
    assert s.get_job(conn, jid)["next_fire"] == hace_un_rato[:16]  # pendiente: se enseña
    _run_que_empezo(conn, jid, ahora.isoformat(timespec="seconds"))  # ya corrió en su hora
    assert due_jobs(conn, ahora) == []
    assert s.get_job(conn, jid)["next_fire"] is None
