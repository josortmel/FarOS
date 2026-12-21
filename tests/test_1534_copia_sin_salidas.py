"""#1534 — un daemon sobre una base que no es la de la casa no habla con el mundo.

El 10-dic a las 09:58 una constructora levantó un daemon sobre una COPIA de la casa (FAROS_HOME a su carpeta,
--db a su copia) y arrancó todo: el timbre sonó dos veces a los cuatro por el relay de verdad, el bot de Telegram
leyó el mismo token que el de la casa y su scheduler habría disparado los jobs agénticos por duplicado. Los tests
ya apagaban el timbre en su conftest, pero una copia levantada a mano no, y los jobs no tenían interruptor.

Ahora, al arrancar, si la base no es la de la casa (la de %LOCALAPPDATA% SIN FAROS_HOME), el daemon pone por
defecto FAROS_TIMBRE=0, FAROS_TELEGRAM=0 y FAROS_JOBS=0, y lo dice en el registro. Lo puesto a mano manda (las e2e
piden su timbre con FAROS_TIMBRE=1); FAROS_COMO_CASA=1 lo deja todo encendido. ECORELAY_WS_URL no cuenta como puesto
a mano: nuestras sesiones la heredan del plugin de relay (16-dic).
"""

import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from faros import daemon, db, jobs, notify, settings
from faros.scheduler import due_jobs

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def casa(tmp_path, monkeypatch):
    """Una «casa de verdad» de mentira: %LOCALAPPDATA%\\AgenticOS\\agenticos.db en una carpeta temporal."""
    local = tmp_path / "local"
    (local / "AgenticOS").mkdir(parents=True)
    base = local / "AgenticOS" / "agenticos.db"
    base.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    return base


def test_la_casa_de_verdad_no_apaga_nada(casa):
    entorno = {}
    assert daemon.apagar_salidas_si_copia(str(casa), entorno) == []
    assert entorno == {}


def test_una_copia_apaga_timbre_telegram_y_jobs(casa, tmp_path):
    copia = tmp_path / "copia" / "agenticos.db"
    entorno = {}
    apagado = daemon.apagar_salidas_si_copia(str(copia), entorno)
    assert entorno == {"FAROS_TIMBRE": "0", "FAROS_TELEGRAM": "0", "FAROS_JOBS": "0"}
    assert apagado == ["timbre", "Telegram", "jobs programados"]


def test_la_copia_de_esta_manana_tambien_es_copia(casa, tmp_path):
    # FAROS_HOME apuntando a la carpeta de la copia: DATA_DIR y DEFAULT_DB son los de la copia, y aun así es copia.
    copia = tmp_path / "casa_c3" / "agenticos.db"
    entorno = {"FAROS_HOME": str(copia.parent)}
    daemon.apagar_salidas_si_copia(str(copia), entorno)
    assert entorno["FAROS_TIMBRE"] == entorno["FAROS_TELEGRAM"] == entorno["FAROS_JOBS"] == "0"


def test_lo_puesto_a_mano_manda(casa, tmp_path):
    # Las e2e dejan el timbre vivo a propósito, apuntado a un relay que no existe (e2e/conftest.py), y lo piden
    # con FAROS_TIMBRE=1: el interruptor puesto a mano es lo único que lo enciende en una copia.
    entorno = {"FAROS_TIMBRE": "1", "ECORELAY_WS_URL": "ws://127.0.0.1:1", "FAROS_TELEGRAM": "1"}
    apagado = daemon.apagar_salidas_si_copia(str(tmp_path / "e2e.db"), entorno)
    assert entorno["FAROS_TIMBRE"] == "1" and entorno["FAROS_TELEGRAM"] == "1" and entorno["FAROS_JOBS"] == "0"
    assert apagado == ["jobs programados"]


def test_la_url_del_relay_heredada_no_enciende_el_timbre(casa, tmp_path):
    # 16-dic, en la prueba de #1558: el plugin de relay pone ECORELAY_WS_URL en TODAS nuestras sesiones
    # (ws://127.0.0.1:19736, el hub de verdad). Una copia lanzada por un agente la hereda, y con la regla del
    # 10-dic eso contaba como «puesto a mano»: el timbre se quedaba vivo, el caso del 10-dic otra vez.
    entorno = {"ECORELAY_WS_URL": "ws://127.0.0.1:19736"}
    apagado = daemon.apagar_salidas_si_copia(str(tmp_path / "copia.db"), entorno)
    assert entorno["FAROS_TIMBRE"] == "0"
    assert apagado == ["timbre", "Telegram", "jobs programados"]


def test_como_casa_lo_deja_todo_encendido(casa, tmp_path):
    entorno = {"FAROS_COMO_CASA": "1"}
    assert daemon.apagar_salidas_si_copia(str(tmp_path / "otra.db"), entorno) == []
    assert entorno == {"FAROS_COMO_CASA": "1"}


def test_con_FAROS_JOBS_0_no_se_lanza_ningun_job(monkeypatch):
    conn = db.connect(":memory:")
    hace_un_rato = (datetime.now() - timedelta(minutes=5)).strftime("%H:%M")
    if hace_un_rato > datetime.now().strftime("%H:%M"):
        pytest.skip("cerca de medianoche")
    j = jobs.create_job(
        conn,
        agent="owner",
        name="Revista",
        prompt="haz la revista",
        schedule={"type": "recurring", "every_days": 1, "at": hace_un_rato},
    )
    dos_dias = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
    conn.execute("UPDATE agent_jobs SET created_at=? WHERE id=?", (dos_dias, j["id"]))
    conn.commit()
    assert [x["id"] for x in due_jobs(conn, datetime.now())] == [j["id"]]  # control: vence
    monkeypatch.setenv("FAROS_JOBS", "0")
    assert due_jobs(conn, datetime.now()) == []


@patch("faros.notify.httpx")
def test_con_FAROS_TELEGRAM_0_notify_no_manda(mock_httpx, monkeypatch):
    conn = db.connect(":memory:")
    settings.patch(conn, "owner", {"telegram_token": "123:ABC", "telegram_chat_id": "999"})
    monkeypatch.setenv("FAROS_TELEGRAM", "0")
    assert notify.telegram(conn, "hola") is False
    mock_httpx.post.assert_not_called()


def _puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(params=["sin_url", "url_heredada"])
def url_del_relay(request):
    # «url_heredada»: como una copia lanzada desde una sesión nuestra, que trae ECORELAY_WS_URL del plugin de
    # relay (16-dic). Apuntada a un relay que no existe, para que la prueba no pueda sonar de verdad.
    return {} if request.param == "sin_url" else {"ECORELAY_WS_URL": "ws://127.0.0.1:1"}


def test_un_daemon_de_verdad_sobre_una_copia_lo_dice_y_no_arranca_el_bot(tmp_path, url_del_relay):
    local, home = tmp_path / "local", tmp_path / "casa_c3"
    (local / "AgenticOS").mkdir(parents=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("FAROS_", "AGENTICOS_")) and k != "ECORELAY_WS_URL"
    }
    env.update(LOCALAPPDATA=str(local), FAROS_HOME=str(home), PYTHONPATH=str(REPO), **url_del_relay)
    p = subprocess.Popen(
        [sys.executable, "-m", "faros.daemon", "--port", str(_puerto_libre())],
        cwd=str(REPO),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    registro = home / "daemon.log"
    try:
        limite = time.monotonic() + 40
        while time.monotonic() < limite:
            texto = registro.read_text(encoding="utf-8") if registro.exists() else ""
            if "scheduler arrancado" in texto:
                break
            time.sleep(0.3)
        time.sleep(1.5)  # el bot arranca en su propia tarea, justo después del scheduler
        texto = registro.read_text(encoding="utf-8") if registro.exists() else ""
    finally:
        p.kill()
        p.wait(timeout=10)
    assert "scheduler arrancado" in texto, texto[-2000:]
    assert "copia de la casa" in texto and "timbre, Telegram, jobs programados" in texto, texto[-2000:]
    assert "bot de Telegram arrancado" not in texto
