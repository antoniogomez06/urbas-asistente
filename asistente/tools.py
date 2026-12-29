"""Lo que el modelo puede pedir. Ninguna herramienta reserva ni cancela: solo lo proponen."""

import json
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date, datetime, time

from psycopg import Connection

from asistente.bookings import BookingError, Bookings
from asistente.dates import long_date
from asistente.embeddings import Embedder
from asistente.rules import Rule
from asistente.search import search

HOUR = re.compile(r"\b(\d{1,2})(?:[:.h](\d{2}))?")


def parse_hour(text: str) -> time:
    """Los modelos escriben la hora de muchas formas: "9:00", "19h", "19:00-20:00".

    time.fromisoformat no sirve: con "19:00-20:00" no da error, entiende "-20:00" como un huso horario.
    """
    match = HOUR.search(text)
    if match is None:
        raise ValueError(f"No es una hora: {text!r}")
    return time(int(match[1]), int(match[2] or 0))


def _tool(name: str, description: str, **params: dict) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": params, "required": list(params)},
        },
    }


def definitions(court_ids: list[str]) -> list[dict]:
    court = {"type": "string", "enum": court_ids, "description": "Pista o zona"}
    day = {"type": "string", "description": "Fecha AAAA-MM-DD, tomada del calendario"}
    return [
        _tool(
            "buscar_normas",
            "Vuelve a buscar en el reglamento con otras palabras, si los artículos que ya tienes no sirven.",
            consulta={"type": "string", "description": "Qué buscar"},
        ),
        _tool("ver_huecos", "Horas libres de una pista o de la barbacoa en un día.", pista=court, fecha=day),
        _tool(
            "proponer_reserva",
            "Prepara una reserva para que el vecino la confirme con un botón. No reserva nada.",
            pista=court,
            fecha=day,
            hora={"type": "string", "description": "Hora de inicio, HH:MM"},
        ),
        _tool(
            "proponer_cancelacion",
            "Prepara la cancelación de una reserva para que el vecino la confirme. No cancela nada.",
            reserva={"type": "integer", "description": "Número de la reserva"},
        ),
    ]


# Lo que se le enseña al vecino mientras espera.
STEPS = {
    "buscar_normas": "Buscando en el reglamento",
    "ver_huecos": "Mirando qué hay libre",
    "proponer_reserva": "Preparando la reserva",
    "proponer_cancelacion": "Preparando la cancelación",
}


@dataclass
class Toolbox:
    """Ejecuta las herramientas y recuerda qué se ha consultado en esta respuesta.

    Cada herramienta abre su conexión y la suelta al terminar. El modelo puede tardar medio minuto
    en contestar y no tiene sentido tener una conexión de la base de datos esperándolo.
    """

    connect: Callable[[], AbstractContextManager[Connection]]
    bookings: Callable[[Connection], Bookings]
    embedder: Embedder
    now: datetime
    consulted: dict[int, Rule] = field(default_factory=dict)
    proposal: dict | None = None

    def court_ids(self) -> list[str]:
        with self.connect() as conn:
            return [c.id for c in self.bookings(conn).courts()]

    def search(self, question: str, limit: int = 4) -> list[Rule]:
        with self.connect() as conn:
            return search(conn, self.embedder, question, limit)

    def look_up(self, query: str) -> str:
        """Los artículos que más se parecen, escritos para el modelo. Quedan apuntados como consultados."""
        found = self.search(query[:600])
        self.consulted |= {r.number: r for r in found}
        return "\n".join(f"[{r.number}] {r.text}" for r in found)

    def pending(self) -> str:
        with self.connect() as conn:
            bookings = self.bookings(conn)
            lines = [
                f"- Reserva {b['id']}: {b['court']}, {long_date(at.date())} a las {at:%H:%M}"
                for b in bookings.mine()
                for at in [b["starts_at"].astimezone(bookings.tz)]
            ]
        return "\n".join(lines) or "Ninguna"

    def run(self, name: str, arguments: str) -> str:
        """El resultado siempre es texto. Si algo falla se le explica al modelo para que rectifique."""
        try:
            args = json.loads(arguments or "{}")
            if name == "buscar_normas":
                return self.look_up(str(args["consulta"]))
            with self.connect() as conn:
                result = self._dispatch(name, args, self.bookings(conn))
        except BookingError as error:
            result = {"error": str(error)}
        except (ValueError, KeyError, TypeError):
            result = {"error": f"Los datos de {name} no son correctos. Revisa el formato y repite"}
        return json.dumps(result, ensure_ascii=False)

    def _dispatch(self, name: str, args: dict, bookings: Bookings) -> object:
        match name:
            case "ver_huecos":
                day = date.fromisoformat(args["fecha"])
                free = bookings.free_slots(args["pista"], day)
                minutes = bookings.court(args["pista"]).slot_minutes
                return {
                    "dia": long_date(day),
                    "libre_a_las": [f"{s.starts_at:%H:%M}" for s in free],
                    "duracion_minutos": minutes,
                }
            case "proponer_reserva":
                self.proposal = bookings.propose_booking(
                    args["pista"], date.fromisoformat(args["fecha"]), parse_hour(args["hora"])
                )
                return {"estado": "pendiente de que el vecino pulse Confirmar"}
            case "proponer_cancelacion":
                self.proposal = bookings.propose_cancel(int(args["reserva"]))
                return {"estado": "pendiente de que el vecino pulse Confirmar"}
            case _:
                return {"error": f"No existe la herramienta {name}"}
