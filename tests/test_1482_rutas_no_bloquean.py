"""#1482: dos rutas async que paraban el daemon entero, escapadas del barrido #1266.

Las encontró Fiel en la línea base de su banco (3-dic, caso c-0012, una de tres pasadas):
- POST /api/harnesses/{name}/models/refresh llamaba a adapter.probe_ids() dentro del `async def`; con la caché
  de modelos vencida eso lanza `claude --help` (run_hidden, timeout 30) en el bucle de eventos.
- POST /api/verify/sweep llamaba a _external_key() dentro de verifier.sweep, que pregunta el saldo de DeepSeek con
  un httpx.get síncrono (timeout 10).
Mismo método que #1222/#1372, sin reloj: lo lento se queda dentro hasta que el test lo suelta, y se mira si
/api/health contestó MIENTRAS seguía dentro.
"""

import asyncio
import threading

import httpx
import pytest

from faros import api, db, settings, verifier
from faros import harness as h
from faros import service as s
from faros.harness.base import HarnessAdapter

TOKEN = "t-1482"
H = {"X-FarOS-Token": TOKEN}
DENTRO, SOLTAR, SALIDO = threading.Event(), threading.Event(), threading.Event()
TOPE = 5.0  # solo para que el test no se cuelgue si el bucle se para: no es la aserción


def _lento(valor):
    DENTRO.set()
    SOLTAR.wait(TOPE)
    SALIDO.set()
    return valor


class _Sonda(HarnessAdapter):
    name = "sonda-1482"
    exe = "claude-de-prueba"

    def describe(self, settings=None, refresh=False):
        return {"name": self.name, "installed": True, "models": []}

    def list_models(self, refresh=False, settings=None):
        return []

    def probe_ids(self):
        return _lento(["claude-de-prueba-1"])  # como un `claude --help` con la caché vencida

    def probe(self, model):
        return True


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "load_token", lambda: TOKEN)
    monkeypatch.setitem(h._FACTORIES, _Sonda.name, _Sonda)
    c = db.connect(str(tmp_path / "faros.db"))
    yield api.create_app(c), c
    c.close()


async def _a_la_vez(app, metodo, ruta, body=None):
    for e in (DENTRO, SOLTAR, SALIDO):
        e.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as cl:
        tarea = asyncio.create_task(cl.request(metodo, ruta, headers=H, json=body))
        for _ in range(int(TOPE * 100)):
            if DENTRO.is_set():
                break
            await asyncio.sleep(0.01)
        r = await cl.get("/api/health")
        mientras_dentro = DENTRO.is_set() and not SALIDO.is_set()
        SOLTAR.set()
        rl = await tarea
        return r.status_code, mientras_dentro, rl.status_code


def test_refresh_de_modelos_no_para_el_daemon(app, monkeypatch):
    a, _ = app
    # El refresco de fondo (refresh_async) NO se lanza de verdad: su hilo sobrevivía al test y guardaba con la
    # conexión del fixture desde otro hilo (ProgrammingError en el CI público, 4-dic). Aquí solo importa que la
    # ruta llegue a pedirlo con los ids de la sonda.
    from faros.harness import model_catalog as mc

    pedidos = []
    monkeypatch.setattr(mc, "refresh_async", lambda exe, ids, probe, on_done: pedidos.append(list(ids)) or True)
    sh, mientras, sl = asyncio.run(
        _a_la_vez(a, "POST", f"/api/harnesses/{_Sonda.name}/models/refresh", {"agent": "owner"})
    )
    assert sh == 200 and sl == 200
    assert mientras, "/api/health solo contestó cuando probe_ids() ya había salido (el refresco para el daemon)"
    assert pedidos == [["claude-de-prueba-1"]]


def test_sweep_no_para_el_daemon_preguntando_el_saldo(app, monkeypatch):
    a, conn = app
    # Una tarea externa hecha, para que el barrido pregunte el saldo de DeepSeek.
    # Clave inventada, construida a trozos para que el barrido de secretos (gitleaks) no la tome por real.
    settings._guardar(conn, "deepseek_api_key", "sk-" + "x" * 32)
    conn.commit()
    t = s.propose_ticket(conn, "owner", "externa 1482", verification_level="external")["ticket"]
    s.accept_ticket(conn, "owner", t["id"])
    s.start_ticket(conn, "owner", t["id"])
    s.complete_ticket(conn, "owner", t["id"], "command_output", "hecho")
    monkeypatch.setattr(verifier, "_hay_saldo", lambda key: _lento(False))  # como un /user/balance que tarda
    sh, mientras, sl = asyncio.run(_a_la_vez(a, "POST", "/api/verify/sweep"))
    assert sh == 200 and sl == 200
    assert mientras, (
        "/api/health solo contestó cuando la pregunta del saldo ya había vuelto (el barrido para el daemon)"
    )
