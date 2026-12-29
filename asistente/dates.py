"""Fechas en español, sin depender del idioma del sistema."""

from datetime import date, timedelta

DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip


def long_date(day: date) -> str:
    return f"{DAYS[day.weekday()]} {day.day} de {MONTHS[day.month - 1]}"


def calendar(today: date, days: int = 14) -> str:
    """Los próximos días con su fecha exacta.

    Los modelos se equivocan calculando qué día cae "el sábado que viene". Es más fiable que lo lean.
    """
    names = {0: "hoy", 1: "mañana", 2: "pasado mañana"}
    lines = []
    for n in range(days + 1):
        day = today + timedelta(days=n)
        extra = f" ({names[n]})" if n in names else ""
        lines.append(f"- {long_date(day)}{extra}: {day.isoformat()}")
    return "\n".join(lines)
