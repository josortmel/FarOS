"""#1541 — Pepe, 10-dic: «¿por qué los html no me aparecen en la biblioteca de faros?».

Un HTML de una clase publicable (faro, informe) solo se publicaba en publicado/, y solo tenía «abrir» (el enlace
para abrirlo fuera de la app, también en el iPad), si era INTERACTIVO (<script, @import, recursos https). Un
informe estático, con su CSS en línea, se veía dentro de la app pero no se podía abrir. Para Pepe una página HTML es
una página, tenga script o no (lo vio Prima en library.py).

Ahora se publica cualquier .html/.htm de las clases publicables, con el mismo filtro de secretos y el mismo
LEER_MAX. «interactivo» queda para lo que necesita su CSP aparte: su /content sigue siendo {abrir}.
"""

from test_850_api import BASE, CSP, H, _id, cl  # noqa: F401  (el mismo árbol temporal y el mismo cliente)
from test_850_library import _filas, _w, mundo  # noqa: F401  (cl la necesita)

from faros import library as L


def test_un_html_estatico_de_una_clase_publicable_sale_con_abrir(cl):
    est = _filas(cl.mundo.conn, titulo="Estatica")[0]
    assert est["interactivo"] == 0 and est["publicado"], est
    assert (cl.mundo.env.publicado_dir / est["publicado"]).read_text(encoding="utf-8").count("hola") == 1
    fila = cl.get(f"/api/library/items/{est['id']}", headers=H).json()
    assert fila["abrir"] == BASE + est["publicado"]
    en_lista = {f["id"]: f["abrir"] for f in cl.get("/api/library/items?limite=500", headers=H).json()}
    assert en_lista[est["id"]] == fila["abrir"]


def test_dentro_de_la_app_el_estatico_se_sigue_viendo_y_el_interactivo_sigue_siendo_abrir(cl):
    est = cl.get(f"/api/library/items/{_id(cl, titulo='Estatica')}/content", headers=H)
    assert est.status_code == 200 and "hola" in est.text and est.headers["content-security-policy"] == CSP
    viva = _filas(cl.mundo.conn, titulo="Página Viva ñandú")[0]
    c = cl.get(f"/api/library/items/{viva['id']}/content", headers=H).json()
    assert c == {"abrir": BASE + viva["publicado"]}


def test_lo_que_no_es_html_sigue_sin_abrir(cl):
    assert cl.get(f"/api/library/items/{_id(cl, titulo='Informe uno')}", headers=H).json()["abrir"] is None


def test_un_html_estatico_con_un_secreto_no_se_publica(cl):
    m = cl.mundo
    _w(
        m.ses / "s1" / "con_clave.html",
        "<html><head><title>Con clave</title></head><body>sk-" + "a" * 30 + "</body></html>",
    )
    L.recorrer(m.conn, m.env)
    fila = _filas(m.conn, titulo="Con clave")[0]
    assert fila["publicado"] == "", fila  # retenido, como un interactivo con secretos
    assert cl.get(f"/api/library/items/{fila['id']}", headers=H).json()["abrir"] is None


def test_uno_registrado_antes_sin_copia_se_publica_en_la_pasada_siguiente(cl):
    # Lo que ya hay en la casa: informes estáticos registrados con publicado NULL y el fichero sin cambiar. La
    # pasada no relee lo que no ha cambiado, salvo que le falte su copia: un HTML de una clase publicable sin
    # copia cuenta como que le falta.
    m = cl.mundo
    est = _filas(m.conn, titulo="Estatica")[0]
    m.conn.execute("UPDATE library_items SET publicado = NULL WHERE id = ?", (est["id"],))
    m.conn.commit()
    (m.env.publicado_dir / est["publicado"]).unlink()
    L.recorrer(m.conn, m.env)
    otra = _filas(m.conn, id=est["id"])[0]
    assert otra["publicado"] and (m.env.publicado_dir / otra["publicado"]).is_file(), otra
