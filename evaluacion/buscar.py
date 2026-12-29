"""Mide si la búsqueda encuentra el artículo correcto, con preguntas escritas como las haría un vecino.

    uv run python -m evaluacion.buscar [modelo ...]

Compara las tres formas de buscar. Acierto@1: el artículo sale el primero. Acierto@4: sale entre los
cuatro que se le dan al modelo. MRR: media de 1 / posición, así que premia que salga arriba.
"""

import json
import sys
from pathlib import Path

import psycopg

from asistente.config import ROOT, Settings
from asistente.embeddings import LocalEmbedder
from asistente.rules import index_rules
from asistente.search import by_meaning, by_words, fuse

QUESTIONS = json.loads((Path(__file__).parent / "preguntas.json").read_text(encoding="utf-8"))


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
        for n, name in enumerate(sys.argv[1:] or [settings.embedding_model]):
            embedder = LocalEmbedder(name)
            index_rules(conn, embedder, settings.rules_file)
            results: dict[str, list] = {"Por palabras": [], "Por significado": [], "Las dos": []}
            for q in QUESTIONS:
                words = by_words(conn, q["pregunta"])
                meaning = by_meaning(conn, embedder, q["pregunta"])
                both = fuse(words, meaning)
                for label, ranking in zip(results, (words, meaning, both), strict=True):
                    results[label].append((ranking, q["articulos"]))
                if not set(both[:4]) & set(q["articulos"]):
                    missed.setdefault(name, []).append(f"{q['pregunta']} (art. {q['articulos'][0]}, salen {both[:4]})")
            for label, rankings in results.items():
                if label == "Por palabras" and n:
                    continue  # no depende del modelo
                a1, a4, mrr = score(rankings)
                model = "" if label == "Por palabras" else name.split("/")[-1]
                print(f"| {label} | {model} | {a1:.0%} | {a4:.0%} | {mrr:.2f} |")
        conn.rollback()
    for name, questions in missed.items():
        print(f"\nNo lo encuentra con {name.split('/')[-1]}:\n")
        for question in questions:
            print(f"- {question}")


if __name__ == "__main__":
    main()
