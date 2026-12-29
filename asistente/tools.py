"""Lo que el modelo puede pedir. Ninguna herramienta reserva ni cancela: solo lo proponen."""

import json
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
            "Busca en el reglamento de la comunidad. Úsala siempre que pregunten si algo se puede "
            "hacer, horarios, límites, multas, dinero o a quién avisar.",
            consulta={"type": "string", "description": "Qué buscar, con palabras del propio vecino"},
        ),
        _tool("ver_huecos", "Horas libres de una pista o de la barbacoa en un día.", pista=court, fecha=day),
        _tool("mis_reservas", "Reservas pendientes del vecino, con su número."),
        _tool(
            "proponer_reserva",
            "Prepara una reserva para que el vecino la confirme con un botón. No reserva nada.",
            pista=court,
            fecha=day,
            hora={"type": "string", "description": "Hora de inicio HH:MM, una de las que da ver_huecos"},
        ),
        _tool(
            "proponer_cancelacion",
            "Prepara la cancelación de una reserva para que el vecino la confirme. No cancela nada.",
            reserva={"type": "integer", "description": "Número que da mis_reservas"},
        ),
    ]


# Lo que se le enseña al vecino mientras espera.
STEPS = {
    "buscar_normas": "Buscando en el reglamento",
    "ver_huecos": "Mirando qué hay libre",
    "mis_reservas": "Consultando tus reservas",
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

    def run(self, name: str, arguments: str) -> str:
        """El resultado siempre es texto. Si algo falla se le explica al modelo para que rectifique."""
        try:
            args = json.loads(arguments or "{}")
            with self.connect() as conn:
                result = self._dispatch(name, args, self.bookings(conn))
        except BookingError as error:
            result = {"error": str(error)}
        except (ValueError, KeyError, TypeError):
            result = {"error": f"Los datos de {name} no son correctos. Revisa el formato y repite"}
        return json.dumps(result, ensure_ascii=False)

    def _dispatch(self, name: str, args: dict, bookings: Bookings) -> object:
        match name:
            case "buscar_normas":
                found = search(bookings.conn, self.embedder, str(args["consulta"])[:300])
                self.consulted |= {r.number: r for r in found}
                return [{"articulo": r.number, "titulo": r.title, "texto": r.body} for r in found]
            case "ver_huecos":
                day = date.fromisoformat(args["fecha"])
                free = bookings.free_slots(args["pista"], day)
                return {"dia": long_date(day), "horas_libres": [f"{s.starts_at:%H:%M}-{s.ends_at:%H:%M}" for s in free]}
            case "mis_reservas":
                return [
                    {
                        "reserva": b["id"],
                        "pista": b["court"],
                        "dia": long_date(b["starts_at"].astimezone(bookings.tz).date()),
                        "hora": f"{b['starts_at'].astimezone(bookings.tz):%H:%M}",
                    }
                    for b in bookings.mine()
                ]
            case "proponer_reserva":
                self.proposal = bookings.propose_booking(
                    args["pista"], date.fromisoformat(args["fecha"]), time.fromisoformat(args["hora"])
                )
                return {"estado": "pendiente de que el vecino pulse Confirmar"}
            case "proponer_cancelacion":
                self.proposal = bookings.propose_cancel(int(args["reserva"]))
                return {"estado": "pendiente de que el vecino pulse Confirmar"}
            case _:
                return {"error": f"No existe la herramienta {name}"}
