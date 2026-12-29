"""Búsqueda en el reglamento, por palabras y por significado a la vez.

Por palabras acierta con los términos exactos ("toldos", "fianza"). Por significado acierta cuando
el vecino lo dice de otra forma ("¿puedo poner la tele alta de madrugada?"). Ninguna gana siempre,
así que se hacen las dos y se juntan las listas.
"""

from psycopg import Connection

from asistente.embeddings import Embedder
from asistente.rules import Rule


def by_words(conn: Connection, question: str, limit: int = 10) -> list[int]:
    # plainto_tsquery exige que estén todas las palabras, demasiado para una pregunta normal.
    # Se cambia el "y" por "o" y ya ordena ts_rank, que premia a quien tiene más.
    rows = conn.execute(
        """
        with q as (select replace(plainto_tsquery('es', %s)::text, '&', '|')::tsquery as query)
        select number from rules, q
         where words @@ query
         order by ts_rank(words, query) desc, number
         limit %s
        """,
        (question, limit),
    ).fetchall()
    return [n for (n,) in rows]


def by_meaning(conn: Connection, embedder: Embedder, question: str, limit: int = 10) -> list[int]:
    rows = conn.execute(
        "select number from rules order by embedding <=> %s::vector, number limit %s",
        (str(embedder.query(question)), limit),
    ).fetchall()
    return [n for (n,) in rows]


def fuse(*rankings: list[int], k: int = 60) -> list[int]:
    """Reciprocal Rank Fusion: cada lista da 1 / (k + posición) puntos.

    Las dos búsquedas puntúan en escalas que no se pueden comparar. Usar la posición en vez de la
    puntuación evita tener que ajustar pesos a mano.
    """
    points: dict[int, float] = {}
    for ranking in rankings:
        for position, number in enumerate(ranking, start=1):
            points[number] = points.get(number, 0) + 1 / (k + position)
    return sorted(points, key=lambda n: (-points[n], n))


def search(conn: Connection, embedder: Embedder, question: str, limit: int = 4) -> list[Rule]:
    best = fuse(by_words(conn, question), by_meaning(conn, embedder, question))[:limit]
    rows = conn.execute("select number, chapter, title, body from rules where number = any(%s)", (best,)).fetchall()
    found = {row[0]: Rule(*row) for row in rows}
    return [found[n] for n in best]
