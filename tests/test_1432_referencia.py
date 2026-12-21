"""#1432: el aviso de «referencia que se pueda abrir» (faros/piezas.py, _REFERENCIA), con la candidata de Prima
(#1417) más los ids de carrera. Los casos son los de su muestra revisada a mano el 26-nov
(Prima/laboratorio/piezas_1346/resultado_1417.txt). Es un aviso: no rechaza nada."""

import pytest

from faros import piezas

T3 = "C1 [salida]: A.\nC2 [fichero]: B.\nC3: C."


def avisa(tmp_path, prueba):
    f = tmp_path / "prueba.txt"
    f.write_text("x")
    p = {
        "C1": {"estado": "cumple", "prueba": "3 passed in 0.1s"},
        "C2": {"estado": "cumple", "prueba": str(f)},
        "C3": {"estado": "cumple", "prueba": prueba},
    }
    r = piezas.validar(T3, "pass", p, "bob", "Pepe")
    return any("C3" in a and "referencia" in a for a in r["avisos"])


# Lo que la regex de antes daba por referencia y NO lo es (muestra de Prima: 11 justos de 12).
@pytest.mark.parametrize(
    "prueba",
    [
        "Write con content de 80.000 caracteres: nada",  # cifra con punto de millar
        "dos versiones que no se hablan, v1.3.2 en los tags",  # versión
        "tras instalar la 3.3.33 funciona",  # versión
        "puede hacer time.sleep de hasta 0,3 s",  # nombre de función
        "el usuario accede bien",  # solo letras a-f: con re.I la de antes lo tomaba por un sha
        "la página estaba defaced",
        "verify PASS (2.ª vuelta)",  # ordinal
    ],
)
def test_avisa_lo_que_no_se_puede_abrir(tmp_path, prueba):
    assert avisa(tmp_path, prueba)


# Lo que sí se puede abrir: no avisa.
@pytest.mark.parametrize(
    "prueba",
    [
        "verify PASS, fiel-1008-93",  # id de carrera (lo añadió Hilo)
        "lo lanzó executor-1600-97",
        "cambiado en faros/piezas.py",
        "lo dice el informe.md",
        "verificada en #1417",
        "commit 2d1f31a",  # sha con cifras
        "commit E32B6FC",  # mayúsculas
        "memoria 5a50e067-66cf-4b22-aea8-a5f4780a4c7a",  # uuid
        "ver https://arxiv.org/abs/2612.04590",
        r"en D:\datos\informes\x",  # ruta de Windows (sin perfil de usuario: el repo es público)
        "en ~/.claude/settings",
        # Referencias reales de las 72 verificaciones del 16 al 20-nov que la candidata perdía (#1432, C2):
        "Copy-Item de faros-reel.gif a la carpeta",  # gif
        "solo cambia esa línea del content.opf",  # opf
        "el enlace al README (github.com/josortmel/x)",  # dominio con ruta, sin https://
        "vuelta atrás: backups/pre_3334_*.db",  # ruta con comodín
    ],
)
def test_no_avisa_lo_que_se_puede_abrir(tmp_path, prueba):
    assert not avisa(tmp_path, prueba)
