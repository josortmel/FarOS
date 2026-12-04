"""#1496: el refresco de modelos nunca se guardaba.

POST /api/harnesses/{name}/models/refresh sondea en un hilo de fondo (model_catalog.refresh_async) y, al acabar,
_save guardaba el resultado con la conexión del daemon DESDE ESE HILO. SQLite lo rechaza («objects created in a thread
can only be used in that same thread»): en producción, daemon_stderr.log lo traía desde el 6-sep y
settings.model_catalog seguía vacío. Aquí se comprueba lo que importa: que el resultado acaba guardado.
"""

import asyncio

import httpx
import pytest

from faros import api, db, settings
from faros import harness as h
from faros.harness import model_catalog as mc
from faros.harness.base import HarnessAdapter

TOKEN = "t-1496"
H = {"X-FarOS-Token": TOKEN}


class _Sonda(HarnessAdapter):
    name = "sonda-1496"
    exe = "claude-de-prueba"

    def describe(self, settings=None, refresh=False):
        return {"name": self.name, "installed": True, "models": []}

    def list_models(self, refresh=False, settings=None):
        return []

    def probe_ids(self):
        return ["claude-de-prueba-1"]

    def probe(self, model):
        return True


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "load_token", lambda: TOKEN)
    monkeypatch.setitem(h._FACTORIES, _Sonda.name, _Sonda)
    c = db.connect(str(tmp_path / "faros.db"))
    yield api.create_app(c), c
    c.close()


async def _refrescar_y_esperar(app, conn, tope=5.0):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as cl:
        r = await cl.post(f"/api/harnesses/{_Sonda.name}/models/refresh", headers=H, json={"agent": "owner"})
        assert r.status_code == 200 and r.json()["started"] is True
        for _ in range(int(tope * 100)):
            await asyncio.sleep(0.01)  # el bucle sigue vivo: lo que el hilo le pase, corre aquí
            if not mc.refresh_state().get("running") and settings.get(conn, "model_catalog"):
                break
    return settings.get(conn, "model_catalog")


def test_el_refresco_de_modelos_queda_guardado(app):
    a, conn = app
    guardado = asyncio.run(_refrescar_y_esperar(a, conn))
    assert guardado, "el refresco terminó y settings.model_catalog sigue vacío"
    assert "claude-de-prueba-1" in str(guardado)
