"""Mide si la búsqueda encuentra el artículo correcto, con preguntas escritas como las haría un vecino.

    uv run python -m evaluacion.buscar [modelo ...]

Compara la búsqueda que usa la aplicación, por significado, con otra por palabras y con las dos
juntas. Acierto@1: el artículo sale el primero. Acierto@4: sale entre los cuatro que se le dan al
modelo. MRR: media de 1 / posición, así que premia que salga arriba.
"""

import json
import sys
from pathlib import Path

import psycopg

from asistente.config import ROOT, Settings
from asistente.embeddings import LocalEmbedder
from asistente.rules import index_rules
from asistente.search import search

QUESTIONS = json.loads((Path(__file__).parent / "preguntas.json").read_text(encoding="utf-8"))
TOP = 10

# Español sin distinguir tildes: "padel" encuentra "pádel".
SPANISH = """
create extension if not exists unaccent;
create text search configuration es (copy = spanish);
alter text search configuration es alter mapping for hword, hword_part, word with unaccent, spanish_stem;
"""


def by_words(conn: psycopg.Connection, question: str) -> list[int]:
    # plainto_tsquery exige que estén todas las palabras, demasiado para una pregunta normal.
    # Se cambia el "y" por "o" y ya ordena ts_rank, que premia a quien tiene más.
    rows = conn.execute(
        """
        with q as (select replace(plainto_tsquery('es', %s)::text, '&', '|')::tsquery as query),
        docs as (select number, setweight(to_tsvector('es', title), 'A') || to_tsvector('es', body) as words from rules)
        select number from docs, q where words @@ query order by ts_rank(words, query) desc, number limit %s
        """,
        (question, TOP),
    ).fetchall()
    return [n for (n,) in rows]


def fuse(*rankings: list[int], k: int = 60) -> list[int]:
    """Reciprocal Rank Fusion: cada lista da 1 / (k + posición) puntos."""
    points: dict[int, float] = {}
    for ranking in rankings:
        for position, number in enumerate(ranking, start=1):
            points[number] = points.get(number, 0) + 1 / (k + position)
    return sorted(points, key=lambda n: (-points[n], n))


def score(rankings: list[tuple[list[int], list[int]]]) -> tuple[float, float, float]:
    first = top4 = reciprocal = 0.0
    for ranking, expected in rankings:
        position = next((i for i, n in enumerate(ranking, 1) if n in expected), None)
        if position:
            first += position == 1
            top4 += position <= 4
            reciprocal += 1 / position
    total = len(rankings)
    return first / total, top4 / total, reciprocal / total


def main() -> None:
    settings = Settings()
    print(f"\n{len(QUESTIONS)} preguntas\n")
    print("| Búsqueda | Modelo | Acierto@1 | Acierto@4 | MRR |")
    print("| --- | --- | ---: | ---: | ---: |")
    missed: dict[str, list[str]] = {}
    with psycopg.connect(settings.database_url) as conn:
        conn.execute((ROOT / "sql" / "esquema.sql").read_text(encoding="utf-8"))
        conn.execute(SPANISH)
        for n, name in enumerate(sys.argv[1:] or [settings.embedding_model]):
            embedder = LocalEmbedder(name)
            index_rules(conn, embedder, settings.rules_file)
            results: dict[str, list] = {"Por palabras": [], "Por significado": [], "Las dos": []}
            for q in QUESTIONS:
                words = by_words(conn, q["pregunta"])
                meaning = [r.number for r in search(conn, embedder, q["pregunta"], TOP)]
                for label, ranking in zip(results, (words, meaning, fuse(words, meaning)), strict=True):
                    results[label].append((ranking, q["articulos"]))
                if not set(meaning[:4]) & set(q["articulos"]):
                    missed.setdefault(name, []).append(
                        f"{q['pregunta']} (art. {q['articulos'][0]}, salen {meaning[:4]})"
                    )
            for label, rankings in results.items():
                if label == "Por palabras" and n:
                    continue  # no depende del modelo
                a1, a4, mrr = score(rankings)
                model = "" if label == "Por palabras" else name.split("/")[-1]
                print(f"| {label} | {model} | {a1:.0%} | {a4:.0%} | {mrr:.2f} |", flush=True)
        conn.rollback()
    for name, questions in missed.items():
        print(f"\nPor significado, {name.split('/')[-1]} no encuentra:\n")
        for question in questions:
            print(f"- {question}")


if __name__ == "__main__":
    main()
