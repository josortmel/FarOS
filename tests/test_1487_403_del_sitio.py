"""#1487 (Prima, 3-dic): TechCrunch da 403 a urls_deterministas casi a diario y la misma URL carga con un navegador.

C1: un servidor local que da 403 sin cabeceras de navegador y 200 con ellas; abrir() lo recupera reintentando.
C2: si el sitio da 403 también con las cabeceras de navegador, el motivo dice «403 del sitio», para que se lea como
hueco de la fuente y no del ítem (el resultado sigue siendo «incierto»).

La comprobación de que el host es público (url_segura) se sustituye: el servidor es local y no es lo que se prueba.
"""

import threading
import urllib.error
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from faros import urls_deterministas as ud

PAGINA = (
    b"<html><head><title>DeepSeek V4.1 Flash beats rivals</title>"
    b'<meta property="article:published_time" content="2026-10-17T10:00:00Z"></head>'
    b"<body><p>Scores 77.0 % on DeepSWE.</p></body></html>"
)


def _servidor(pide_navegador: bool):
    peticiones = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            ua = self.headers.get("User-Agent", "")
            accept = self.headers.get("Accept", "")
            peticiones.append((ua, accept))
            navegador = "Chrome/" in ua and "text/html" in accept
            if pide_navegador and not navegador:
                self.send_response(403)
                self.end_headers()
                return
            if not pide_navegador:  # este sitio no deja pasar a nadie
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGINA)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, peticiones


@pytest.fixture
def sin_comprobacion_de_host(monkeypatch):
    monkeypatch.setattr(ud, "url_segura", lambda url, resolver=None: None)


def test_c1_un_403_por_no_parecer_navegador_se_recupera(sin_comprobacion_de_host):
    srv, peticiones = _servidor(pide_navegador=True)
    try:
        final, titulo, _ = ud.abrir(f"http://127.0.0.1:{srv.server_port}/item")
    finally:
        srv.shutdown()
    assert titulo == "DeepSeek V4.1 Flash beats rivals"
    assert len(peticiones) == 2, peticiones  # la de siempre y el reintento
    assert "Chrome/" in peticiones[1][0] and "text/html" in peticiones[1][1]


def test_c1_las_cabeceras_de_navegador_no_llevan_datos_de_casa():
    texto = " ".join(ud.CABECERAS_NAVEGADOR.values()).lower()
    for nada in ("pepe", "hilo", "faros", "agenticos", "@", "josortmel"):
        assert nada not in texto, nada


def test_c2_si_sigue_en_403_el_motivo_dice_403_del_sitio(sin_comprobacion_de_host):
    srv, peticiones = _servidor(pide_navegador=False)
    url = f"http://127.0.0.1:{srv.server_port}/item"
    try:
        with pytest.raises(urllib.error.HTTPError):
            ud.abrir(url)
    finally:
        srv.shutdown()
    assert len(peticiones) == 2, peticiones

    def abrir(u):
        raise urllib.error.HTTPError(u, 403, "Forbidden", {}, None)

    lin = "[nos toca] DeepSeek V4.1 Flash — https://techcrunch.com/2026/10/17/x/ — 2026-10-17 — TechCrunch — 77,0 %"
    r = ud.comprobar_linea(lin, date(2026, 10, 19), abrir)
    assert r["resultado"] == "incierto"
    assert "403 del sitio" in r["motivo"], r["motivo"]


def test_otro_error_http_no_reintenta(sin_comprobacion_de_host):
    peticiones = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            peticiones.append(1)
            self.send_response(500)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(urllib.error.HTTPError):
            ud.abrir(f"http://127.0.0.1:{srv.server_port}/item")
    finally:
        srv.shutdown()
    assert len(peticiones) == 1
