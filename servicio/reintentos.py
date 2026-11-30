"""Calendario de reintentos del correo (RF20).

Cuando una alerta no se puede enviar, el sistema reintenta al minuto, a los 5 minutos y luego cada 15 minutos.
Este módulo es solo esa regla de tiempo, como función pura: no usa base de datos, ni correo, ni el reloj real
(la hora llega por parámetro). Así se prueba sin esperar y sin red.

Cómo funciona: `ESPERAS_EN_SEGUNDOS` lista las esperas de los primeros intentos y la última se repite para
todos los siguientes. Tras el 1.er intento fallido se espera 1 min, tras el 2.º 5 min y del 3.º en adelante 15 min.

Se relaciona con: no depende de otros módulos del proyecto · lo usará `servicio/notificador.py` (RF20) para
calcular el `proximo_reintento` de cada alerta pendiente, y lo prueba `pruebas/test_reintentos.py`.
"""
from datetime import datetime, timedelta

ESPERAS_EN_SEGUNDOS = (60, 300, 900)  # 1 min, 5 min y luego cada 15 min


def proximo_reintento(intentos_hechos: int, ahora: datetime) -> datetime:
    """Hora del siguiente intento, contando los intentos fallidos que ya se hicieron.

    intentos_hechos: cuántos intentos de envío fallaron hasta ahora; debe ser 1 o más.
    ahora: la hora actual (la pasa quien llama, para no depender del reloj real).
    Lanza ValueError si `intentos_hechos` es menor que 1.
    """
    if intentos_hechos < 1:
        raise ValueError("intentos_hechos debe ser 1 o más: el reintento se calcula después de un intento fallido")
    # Pasado el último escalón de la lista, se sigue usando el último: de ahí en adelante, cada 15 minutos.
    posicion = min(intentos_hechos, len(ESPERAS_EN_SEGUNDOS)) - 1
    return ahora + timedelta(seconds=ESPERAS_EN_SEGUNDOS[posicion])
