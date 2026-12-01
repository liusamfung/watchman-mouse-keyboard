"""Evaluador de umbrales (RF19): crea la alerta al 90 % y al 100 % del límite de vida útil de un periférico.

Compara el desgaste de cada periférico con el límite que su modelo garantiza (RF17) y, cuando lo alcanza,
guarda una alerta `pendiente` en la tabla `alerta`. El envío por correo lo hace después el notificador (RF20):
este módulo solo decide si hay que avisar y deja la alerta lista, antes de intentar enviar nada (RNF12).

Cómo funciona:
- El límite es por elemento (por ejemplo, por tecla), así que el porcentaje de cada tipo de conteo sale del
  elemento más gastado y no de la suma de todos (ver `UsoDeConteo` en `comun/repositorio.py`).
- Entre los tipos de conteo con límite se toma el más gastado. Si llegó al 90 % se crea la alerta de 90 y, si
  llegó al 100 %, también la de 100. Si el contador cruza ambos umbrales de golpe, se crean las dos.
- Es seguro repetirlo cada minuto o después de un reinicio: `crear_alerta` apoya el índice único
  `(id_periferico, umbral)` y no duplica (una sola alerta por periférico y umbral).
- Un modelo sin límite (por ejemplo, uno "desconocido") no genera alertas ni errores, y un periférico retirado
  tampoco avisa.
- La comparación usa fracciones exactas, no decimales, para que 18 000 de 20 000 sea justo el 90 %.
- Soporte TI puede apagar el aviso del 90 % o el del 100 % en la pantalla Configuración (RNF9): se guarda en
  `configuracion` (`umbral_aviso` y `umbral_critico`, "0" = desactivado) y el evaluador lo lee en cada ronda.

Privacidad (RNF4): el nombre del elemento más gastado solo se guarda en el `detalle` de la alerta (por ejemplo,
"Q 91 %", con una tecla inventada), como dice el esquema. Este módulo no escribe nada en logs.

Se relaciona con: usa `comun/repositorio.py` (`listar_perifericos`, `obtener_periferico`,
`totales_por_elemento`, `leer_configuracion` y `crear_alerta`; tablas `limite_modelo`, `contador_diario`,
`configuracion` y `alerta`) y `servicio/sesion.py` (`texto_iso`) · lo usan `servicio/guardador.py` (lo invoca
después de guardar los contadores), `ui/pantallas/pantalla_p08.py` (las claves de los umbrales) y
`pruebas/test_evaluador.py`.
"""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from comun.repositorio import Repositorio, ResumenPeriferico, UsoDeConteo
from servicio.sesion import texto_iso

UMBRALES = (90, 100)  # porcentajes del límite en los que se avisa (RF19)

# Claves de `configuracion` con las que la pantalla P08 enciende o apaga cada aviso (RNF9). Valen "90" y "100" (el valor del
# umbral) cuando el aviso está activo y "0" cuando Soporte TI lo desactivó. Si la clave no existe, el aviso está activo.
CLAVE_UMBRAL_AVISO = "umbral_aviso"
CLAVE_UMBRAL_CRITICO = "umbral_critico"
CLAVES_DE_UMBRALES = {90: CLAVE_UMBRAL_AVISO, 100: CLAVE_UMBRAL_CRITICO}
VALOR_DESACTIVADO = "0"


@dataclass(frozen=True, slots=True)
class AlertaCreada:
    """Una alerta que se acaba de crear. `detalle` trae el elemento más gastado y su porcentaje (por ejemplo "Q 91 %")."""

    id_periferico: int
    umbral: int
    detalle: str


def _fraccion_de_uso(uso: UsoDeConteo) -> Fraction | None:
    """Qué parte del límite lleva gastada el elemento más usado de este tipo de conteo. None si el modelo no tiene límite."""
    if uso.limite is None:
        return None
    return Fraction(uso.mayor_uso, uso.limite)


class EvaluadorDeUmbrales:
    """Revisa el desgaste de los periféricos y crea las alertas pendientes del 90 % y del 100 %."""

    def __init__(self, repositorio: Repositorio, reloj: Callable[[], datetime] = datetime.now) -> None:
        """
        repositorio: la base donde se leen los límites y los contadores y se guardan las alertas.
        reloj: hora actual para la fecha de creación de la alerta; las pruebas lo reemplazan por uno falso.
        """
        self._repositorio: Repositorio = repositorio
        self._reloj: Callable[[], datetime] = reloj

    def evaluar_todos(self) -> list[AlertaCreada]:
        """Revisa todos los periféricos activos. Se usa al iniciar el servicio, para no perder una alerta si el
        programa se cerró justo después de guardar los contadores y antes de evaluarlos (RNF12).

        Lanza sqlite3.Error si la base falla; quien llama decide qué hacer (el guardador lo cuenta y sigue).
        """
        return self._evaluar_resumenes(self._repositorio.listar_perifericos(incluir_retirados=False))

    def evaluar_perifericos(self, ids_perifericos: Iterable[int]) -> list[AlertaCreada]:
        """Revisa solo los periféricos indicados (los que acaban de sumar desgaste). Ignora los que no existen.

        Lanza sqlite3.Error si la base falla.
        """
        resumenes: list[ResumenPeriferico] = []
        for id_periferico in sorted(set(ids_perifericos)):
            resumen = self._repositorio.obtener_periferico(id_periferico)
            if resumen is not None:
                resumenes.append(resumen)
        return self._evaluar_resumenes(resumenes)

    def umbrales_activos(self) -> tuple[int, ...]:
        """Los umbrales de `UMBRALES` que Soporte TI no desactivó en la pantalla Configuración (RNF9)."""
        return tuple(
            umbral for umbral in UMBRALES
            if self._repositorio.leer_configuracion(CLAVES_DE_UMBRALES[umbral]) != VALOR_DESACTIVADO
        )

    def _evaluar_resumenes(self, resumenes: Iterable[ResumenPeriferico]) -> list[AlertaCreada]:
        """Evalúa cada periférico y junta las alertas que se crearon (las que ya existían no cuentan)."""
        activos = self.umbrales_activos()  # se lee una vez por ronda, no una vez por periférico
        creadas: list[AlertaCreada] = []
        for resumen in resumenes:
            creadas.extend(self._evaluar(resumen, activos))
        return creadas

    def _evaluar(self, resumen: ResumenPeriferico, activos: tuple[int, ...]) -> list[AlertaCreada]:
        """Crea las alertas de los umbrales activos que el periférico ya alcanzó y que todavía no tenían alerta."""
        if not resumen.activo:
            return []  # un periférico retirado ya no se va a gastar: no tiene sentido avisar
        con_limite = [(uso, fraccion) for uso in resumen.usos if (fraccion := _fraccion_de_uso(uso)) is not None]
        if not con_limite:
            return []  # modelo sin límite configurado: no hay contra qué comparar
        peor_uso, peor_fraccion = max(con_limite, key=lambda par: par[1])

        umbrales_alcanzados = [umbral for umbral in activos if peor_fraccion * 100 >= umbral]
        if not umbrales_alcanzados:
            return []

        detalle = self._detalle(resumen.id, peor_uso, peor_fraccion)
        fecha = texto_iso(self._reloj())
        creadas: list[AlertaCreada] = []
        for umbral in umbrales_alcanzados:
            # `crear_alerta` devuelve False si ya existía: así repetir la evaluación nunca duplica.
            if self._repositorio.crear_alerta(resumen.id, umbral, fecha, detalle):
                creadas.append(AlertaCreada(resumen.id, umbral, detalle))
        return creadas

    def _detalle(self, id_periferico: int, uso: UsoDeConteo, fraccion: Fraction) -> str:
        """Texto de la alerta: el elemento más gastado y su porcentaje entero (por ejemplo "Q 91 %").

        Si dos elementos empatan, gana el primero por orden alfabético, para que el texto sea siempre el mismo.
        """
        totales = self._repositorio.totales_por_elemento(id_periferico, uso.tipo_conteo)
        elemento = min(totales, key=lambda nombre: (-totales[nombre], nombre)) if totales else uso.tipo_conteo
        return f"{elemento} {int(fraccion * 100)} %"
