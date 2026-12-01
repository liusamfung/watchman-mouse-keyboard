"""Pruebas de la tabla de trazabilidad `docs/trazabilidad.md` (RNF5, issue #21).

Con qué datos: los propios documentos `docs/trazabilidad.md` y `docs/requerimientos.md`, leídos como texto, y el árbol de archivos del
repositorio. No importa código ni abre la base. Comprueba que la tabla tenga una fila por cada requisito de `requerimientos.md`
(RF1 a RF23 y RNF1 a RNF12, ni una más ni una menos), que cada requisito tenga al menos un archivo, una prueba (salvo los que no la
tienen y lo dicen) y un pull request, que todos los enlaces a archivos apunten a algo que existe y que todos los enlaces a pull
requests sean del repositorio. Así la tabla no se pudre sola cuando alguien renombra un archivo.

Se relaciona con: usa `docs/trazabilidad.md` y `docs/requerimientos.md` · lo ejecuta pytest.
"""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
DOCS = RAIZ / "docs"
TRAZABILIDAD = DOCS / "trazabilidad.md"
REPOSITORIO = "https://github.com/liusamfung/watchman-mouse-keyboard"

ENLACE_A_ARCHIVO = re.compile(r"\]\((\.\./[^)\s]+|[A-Za-z0-9_\-]+\.md)\)")
ENLACE_A_PULL_REQUEST = re.compile(r"\[#(\d+)\]\(([^)]+)\)")
REQUISITO = r"R(?:NF|F)\d+"  # RF1… o RNF1…


def _requisitos_de(documento: Path) -> list[str]:
    """Los identificadores (RF1…, RNF1…) de las filas de una tabla de requisitos, en orden de aparición."""
    return re.findall(rf"^\| \**({REQUISITO})\** \|", documento.read_text(encoding="utf-8"), flags=re.MULTILINE)


def _filas() -> dict[str, list[str]]:
    """Las celdas de cada fila de requisito de la trazabilidad: identificador → [requerimiento, archivos, pruebas, pull requests, estado]."""
    filas: dict[str, list[str]] = {}
    for linea in TRAZABILIDAD.read_text(encoding="utf-8").splitlines():
        coincidencia = re.match(rf"^\| \*\*({REQUISITO})\*\* \|(.*)\|$", linea)
        if coincidencia:
            filas[coincidencia.group(1)] = [celda.strip() for celda in coincidencia.group(2).split(" | ")]
    return filas


def test_hay_una_fila_por_cada_requisito_de_requerimientos_md_y_ninguna_mas() -> None:
    esperados = _requisitos_de(DOCS / "requerimientos.md")

    assert len(esperados) == 35 and len(set(esperados)) == 35      # RF1–RF23 y RNF1–RNF12
    assert list(_filas()) == esperados                              # las mismas filas y en el mismo orden


def test_cada_fila_tiene_las_cinco_celdas() -> None:
    for ident, celdas in _filas().items():
        assert len(celdas) == 5, f"{ident} tiene {len(celdas)} celdas en lugar de 5"
        assert all(celdas), f"{ident} tiene una celda vacía"


@pytest.mark.parametrize("ident", [f"RF{n}" for n in range(1, 24)] + [f"RNF{n}" for n in range(1, 13)])
def test_cada_requisito_tiene_archivos_y_al_menos_un_pull_request(ident: str) -> None:
    _, archivos, pruebas, pull_requests, estado = _filas()[ident]

    assert ENLACE_A_ARCHIVO.search(archivos), f"{ident} no cita ningún archivo"
    assert ENLACE_A_PULL_REQUEST.search(pull_requests), f"{ident} no cita ningún pull request"
    assert ENLACE_A_ARCHIVO.search(pruebas) or pruebas == "—", f"{ident}: la celda de pruebas no tiene ni un enlace ni un guion"
    assert estado.startswith(("Hecho", "En revisión")), f"{ident}: el estado debe empezar con «Hecho» o «En revisión»"


def test_un_requisito_sin_prueba_automatica_lo_dice_en_su_estado() -> None:
    for ident, (_, _, pruebas, _, estado) in _filas().items():
        if pruebas == "—":
            assert "prueba automática" in estado, f"{ident} no tiene pruebas y su estado no explica por qué"


def test_todos_los_enlaces_a_archivos_apuntan_a_algo_que_existe() -> None:
    texto = TRAZABILIDAD.read_text(encoding="utf-8")
    enlaces = [coincidencia.group(1) for coincidencia in ENLACE_A_ARCHIVO.finditer(texto)]

    assert len(enlaces) > 100                                       # la tabla cita muchos archivos: si no llega, algo se rompió al leerla
    for enlace in enlaces:
        destino = (DOCS / enlace).resolve()
        assert destino.exists(), f"el enlace {enlace} no apunta a ningún archivo"
        assert destino.is_relative_to(RAIZ), f"el enlace {enlace} sale del repositorio"


def test_todos_los_enlaces_a_pull_requests_son_de_este_repositorio() -> None:
    texto = TRAZABILIDAD.read_text(encoding="utf-8")

    enlaces = [(coincidencia.group(1), coincidencia.group(2)) for coincidencia in ENLACE_A_PULL_REQUEST.finditer(texto)]
    assert enlaces
    for numero, direccion in enlaces:
        assert direccion == f"{REPOSITORIO}/pull/{numero}", f"el pull request #{numero} apunta a {direccion}"


def test_las_pruebas_citadas_son_archivos_de_prueba_o_de_la_guia_de_windows() -> None:
    for ident, (_, _, pruebas, _, _) in _filas().items():
        for coincidencia in re.finditer(r"\]\(\.\./([^)]+)\)", pruebas):
            ruta = coincidencia.group(1)
            assert ruta.startswith(("pruebas/", "capturador/pruebas/", "docs/pruebas-en-windows.md")), f"{ident}: «{ruta}» no es una prueba"


def test_la_tabla_dice_que_falta_comprobar_con_una_persona_lo_que_no_se_puede_automatizar() -> None:
    texto = TRAZABILIDAD.read_text(encoding="utf-8")

    assert "## Lo que falta comprobar con una persona" in texto
    for pendiente in ("corriente", "Cerrar sesión", "correo real"):
        assert pendiente in texto, f"falta mencionar: {pendiente}"
