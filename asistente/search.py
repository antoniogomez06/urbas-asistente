"""Búsqueda en el reglamento por significado.

Encuentra el artículo aunque el vecino lo diga con otras palabras: "¿puedo poner un enchufe para mi
Tesla?" lleva a "Cargar el coche eléctrico". La primera versión la combinaba con una búsqueda por
palabras, que es lo que se suele recomendar. Al medirlo salía peor, así que se quitó. Las cuentas
están en evaluacion/buscar.py.
"""

from psycopg import Connection

from asistente.embeddings import Embedder
from asistente.rules import Rule


def search(conn: Connection, embedder: Embedder, question: str, limit: int = 4) -> list[Rule]:
    rows = conn.execute(
        "select number, chapter, title, body from rules order by embedding <=> %s::vector, number limit %s",
        (str(embedder.query(question)), limit),
    ).fetchall()
    return [Rule(*row) for row in rows]
