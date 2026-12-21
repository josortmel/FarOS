"""#1546 — sale de #1541 (10-dic). _publicar copiaba a publicado/ SOLO el fichero HTML, así que una página que
enlaza sus imágenes o estilos por ruta relativa («img/x.jpg», «recursos/estilo.css») se abría sin ellos con
«abrir» (3 de 88 páginas en la casa: Velum, la trama de Las Tierras Rotas y una página de SAS guardada sin su
carpeta).

Ahora los recursos relativos que existen DENTRO de la carpeta de la página se copian a publicado/<nombre>_r/,
con la misma estructura (así un url() de su CSS sigue resolviendo), y la copia del HTML apunta ahí. Los de texto
(css, js, svg…) pasan el mismo filtro de secretos que la página: el que no lo pasa no se copia. Nada que salga de
la carpeta de la página («../»), nada absoluto ni con esquema, y nada que sea otra página HTML.
"""

import json
import shutil
from pathlib import Path

import pytest

from faros import db
from faros import library as L

TOKEN = "t" * 32
SECRETO = "sk-" + "a" * 30


def _w(p: Path, datos) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(datos, bytes):
        p.write_bytes(datos)
    else:
        p.write_text(datos, encoding="utf-8")
    return p


@pytest.fixture
def m(tmp_path):
    ses = tmp_path / "Faro" / "Sesiones"
    rj = tmp_path / "raices.json"
    rj.write_text(
        json.dumps([{"clase": "faro", "ruta": str(ses), "tipo": "carpeta", "patrones": ["*.html"], "recursivo": True}]),
        encoding="utf-8",
    )
    env = L.Entorno(raices=L.cargar_raices(rj), publicado_dir=tmp_path / "pub", token=TOKEN)
    conn = db.connect(tmp_path / "faros.db")
    cede, L.CEDER_S = L.CEDER_S, 0.0
    yield type("M", (), {"t": tmp_path, "ses": ses, "env": env, "conn": conn})
    L.CEDER_S = cede
    conn.close()


def _pagina(m, html: str, nombre="pagina.html", carpeta="trama"):
    return _w(m.ses / carpeta / nombre, html)


def _publicada(m, titulo):
    L.recorrer(m.conn, m.env)
    fila = m.conn.execute("SELECT publicado FROM library_items WHERE titulo = ?", (titulo,)).fetchone()
    assert fila and fila[0], f"«{titulo}» no se publicó: {fila}"
    return m.env.publicado_dir / fila[0]


HTML = (
    "<html><head><title>Trama</title><link rel='stylesheet' href='recursos/estilo.css'></head><body>"
    "<img src='img/mapa.jpg' alt='mapa'><img src=\"img/mapa.jpg?v=2\"><script src='recursos/app.js'></script>"
    "<a href='#capitulo'>ir</a> <a href='https://ejemplo.org/x.png'>fuera</a> <a href='otra.html'>otra</a>"
    "<img src='../fuera/secreto.png'><img src='/abs/x.png'><img src='data:image/png;base64,AAAA'>"
    "<img src='img/no_existe.png'></body></html>"
)


def _arbol(m):
    _w(m.ses / "trama" / "img" / "mapa.jpg", b"\xff\xd8JPEG-de-prueba")
    _w(m.ses / "trama" / "recursos" / "estilo.css", "body{background:url(fondo.png)} h1{color:red}")
    _w(m.ses / "trama" / "recursos" / "fondo.png", b"\x89PNG-fondo")
    _w(m.ses / "trama" / "recursos" / "app.js", "console.log('hola')")
    _w(m.ses / "trama" / "otra.html", "<html><head><title>Otra</title></head><body>otra</body></html>")
    _w(m.ses / "fuera" / "secreto.png", b"no-deberia-salir")
    return _pagina(m, HTML)


def test_las_imagenes_y_estilos_relativos_viajan_con_la_pagina(m):
    _arbol(m)
    pub = _publicada(m, "Trama")
    rdir = pub.with_name(pub.stem + "_r")
    assert (rdir / "img" / "mapa.jpg").read_bytes() == b"\xff\xd8JPEG-de-prueba"
    assert (rdir / "recursos" / "estilo.css").is_file() and (rdir / "recursos" / "app.js").is_file()
    # el url() del CSS resuelve junto al CSS copiado: el fondo viaja también
    assert (rdir / "recursos" / "fondo.png").read_bytes() == b"\x89PNG-fondo"
    html = pub.read_text(encoding="utf-8")
    pref = rdir.name + "/"
    assert f"src='{pref}img/mapa.jpg'" in html and f'src="{pref}img/mapa.jpg?v=2"' in html
    assert f"href='{pref}recursos/estilo.css'" in html and f"src='{pref}recursos/app.js'" in html


def test_lo_que_no_es_un_recurso_de_la_carpeta_no_se_toca_ni_se_copia(m):
    _arbol(m)
    pub = _publicada(m, "Trama")
    rdir = pub.with_name(pub.stem + "_r")
    html = pub.read_text(encoding="utf-8")
    for igual in (
        "href='#capitulo'",
        "href='https://ejemplo.org/x.png'",
        "href='otra.html'",
        "src='../fuera/secreto.png'",
        "src='/abs/x.png'",
        "src='data:image/png;base64,AAAA'",
        "src='img/no_existe.png'",
    ):
        assert igual in html, igual
    copiados = {p.relative_to(rdir).as_posix() for p in rdir.rglob("*") if p.is_file()}
    assert copiados == {"img/mapa.jpg", "recursos/estilo.css", "recursos/fondo.png", "recursos/app.js"}, copiados
    assert not any("secreto" in p.name for p in m.env.publicado_dir.rglob("*"))


def test_un_recurso_de_texto_con_un_secreto_no_se_copia(m):
    _arbol(m)
    _w(m.ses / "trama" / "recursos" / "app.js", f"const k = '{SECRETO}'")
    pub = _publicada(m, "Trama")
    rdir = pub.with_name(pub.stem + "_r")
    assert not (rdir / "recursos" / "app.js").exists()
    assert (rdir / "img" / "mapa.jpg").is_file()  # el resto sí
    assert "src='recursos/app.js'" in pub.read_text(encoding="utf-8")  # sin copia, la ruta se queda como estaba


def test_una_pagina_sin_recursos_relativos_no_crea_carpeta(m):
    _pagina(m, "<html><head><title>Sola</title></head><body>hola</body></html>", carpeta="sola")
    pub = _publicada(m, "Sola")
    assert not pub.with_name(pub.stem + "_r").exists()
    assert pub.read_text(encoding="utf-8").count("hola") == 1


def test_el_barrido_de_restos_respeta_la_carpeta_de_una_pagina_viva_y_quita_la_de_una_que_se_fue(m):
    p = _arbol(m)
    pub = _publicada(m, "Trama")
    rdir = pub.with_name(pub.stem + "_r")
    L.recorrer(m.conn, m.env)  # otra pasada sin cambios: la carpeta sigue
    assert (rdir / "img" / "mapa.jpg").is_file()
    huerfana = m.env.publicado_dir / "999-vieja_r"
    _w(huerfana / "x.png", b"x")
    L.recorrer(m.conn, m.env)
    assert not huerfana.exists(), "una carpeta de recursos que ninguna fila cita se borra"
    p.unlink()
    for _ in range(3):
        L.recorrer(m.conn, m.env)  # dos faltas: ausente y despublicada
    assert not pub.exists() and not rdir.exists()


def test_una_pagina_publicada_antes_de_los_recursos_se_vuelve_a_publicar_con_ellos(m):
    # 17-dic, tras instalar la 3.3.63: las páginas que ya estaban publicadas y no han cambiado se daban por
    # vigentes, así que Velum y la trama de Las Tierras Rotas (las que dieron pie a #1546) seguían sin imágenes.
    # Estado de antes de la 3.3.63: la página publicada SIN su carpeta de recursos, con las rutas sin prefijo y sin
    # la marca de «recursos al día» en publicado/.
    _arbol(m)
    pub = _publicada(m, "Trama")
    rdir = pub.with_name(pub.stem + "_r")
    marca = m.env.publicado_dir / L.MARCA_RECURSOS
    assert marca.is_file()  # la primera pasada la deja
    pub.write_text(HTML, encoding="utf-8")
    shutil.rmtree(rdir)
    marca.unlink()
    L.recorrer(m.conn, m.env)  # sin tocar la página de origen
    assert (rdir / "img" / "mapa.jpg").is_file()
    assert f"src='{rdir.name}/img/mapa.jpg'" in pub.read_text(encoding="utf-8")
    assert marca.is_file()
    antes = pub.stat().st_mtime_ns
    L.recorrer(m.conn, m.env)  # con la marca puesta, una sola vez: la siguiente pasada no la vuelve a publicar
    assert pub.stat().st_mtime_ns == antes


def test_una_pagina_cuyos_recursos_no_existen_no_se_republica_en_cada_pasada(m):
    # La de SAS (1564) cita ~90 recursos que no están en disco: no hay nada que copiar, sigue vigente.
    _pagina(m, "<html><head><title>Sas</title></head><body><img src='img/no_esta.png'></body></html>", carpeta="sas")
    pub = _publicada(m, "Sas")
    antes = pub.stat().st_mtime_ns
    L.recorrer(m.conn, m.env)
    assert pub.stat().st_mtime_ns == antes


def test_despublicar_una_pagina_quita_tambien_su_carpeta_de_recursos_en_el_momento(m):
    # _borrar_publicado se llama también fuera de una pasada (sin el barrido del final): no puede dejar la carpeta.
    _arbol(m)
    pub = _publicada(m, "Trama")
    rdir = pub.with_name(pub.stem + "_r")
    assert rdir.is_dir()
    L._borrar_publicado(m.env, pub.name)
    assert not pub.exists() and not rdir.exists()
    L._borrar_publicado(m.env, "../" + pub.name)  # un nombre que no tiene la forma de _publicar no borra nada
