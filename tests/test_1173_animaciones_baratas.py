"""#1173 (Pepe, 26-nov, decisión 143): dos movimientos de app.css que la skill animation-performance cazó.

1. El brillo de «en marcha» (pulse-glow) animaba text-shadow en bucle: con cuatro brillos en pantalla, 362
   repintados en 3 s medidos con el trazado de Chromium. Con filter: drop-shadow lo anima el compositor: 0.
   No vale cambiarlo a opacity: el texto bajaría del 4.5:1 (T3.2).
2. La rejilla del mes declaraba transition: flex-basis de auto a 44 %, que no se interpola: nunca se animó.
"""

import re
from pathlib import Path

CSS = Path(__file__).resolve().parents[1] / "app" / "renderer" / "css" / "app.css"


def _keyframes(texto, nombre):
    m = re.search(r"@keyframes\s+" + re.escape(nombre) + r"\s*\{", texto)
    assert m, f"no encuentro @keyframes {nombre}"
    i, nivel = m.end(), 1
    while nivel:
        nivel += {"{": 1, "}": -1}.get(texto[i], 0)
        i += 1
    return texto[m.end() : i]


def test_el_brillo_en_marcha_no_repinta_el_texto():
    cuerpo = _keyframes(CSS.read_text(encoding="utf-8"), "pulse-glow")
    assert "text-shadow" not in cuerpo, "pulse-glow vuelve a animar text-shadow: repinta en cada fotograma"
    assert "opacity" not in cuerpo, "pulse-glow no puede bajar la opacidad del texto (T3.2, 4.5:1)"
    assert "filter" in cuerpo


def test_la_rejilla_del_mes_no_declara_una_transicion_que_no_existe():
    texto = re.sub(
        r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S
    )  # el comentario que lo explica no cuenta
    declaraciones = re.findall(r"transition[^;{}]*flex-basis", texto)
    assert not declaraciones, f"transition de flex-basis: no se interpola desde auto ({declaraciones})"
