"""Lee el reglamento y lo guarda en la base de datos, un artículo por fila."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from psycopg import Connection

from asistente.embeddings import Embedder

ARTICLE = re.compile(r"^### Artículo (\d+)\. (.+)$")


@dataclass(frozen=True)
class Rule:
    number: int
    chapter: str
    title: str
    body: str

    @property
    def text(self) -> str:
        return f"{self.title}. {self.body}"


def parse_rules(markdown: str) -> list[Rule]:
    """Parte el documento por artículos, que es como está pensado y como se cita.

    Cortar cada tantos caracteres es más general, pero aquí dejaría normas a medias.
    """
    rules: list[Rule] = []
    chapter, number, title, body = "", 0, "", []

    def close() -> None:
        if number:
            rules.append(Rule(number, chapter, title, " ".join(body)))

    for line in markdown.splitlines():
        if match := ARTICLE.match(line):
            close()
            number, title, body = int(match[1]), match[2].strip(), []
        elif line.startswith("## "):
            close()
            chapter, number = line[3:].strip(), 0
        elif number and line.strip():
            body.append(line.strip())
    close()

    numbers = [r.number for r in rules]
    if len(numbers) != len(set(numbers)):
        raise ValueError("Hay artículos con el número repetido")
    return rules


def index_rules(conn: Connection, embedder: Embedder, path: Path) -> int:
    """Deja la tabla igual que el documento. Solo recalcula los artículos que han cambiado."""
    rules = parse_rules(path.read_text(encoding="utf-8"))
    stored = dict(conn.execute("select number, fingerprint from rules").fetchall())

    def fingerprint(rule: Rule) -> str:
        return hashlib.sha256(f"{embedder.name}|{rule.chapter}|{rule.text}".encode()).hexdigest()

    changed = [r for r in rules if stored.get(r.number) != fingerprint(r)]
    if changed:
        for rule, vector in zip(changed, embedder.documents([r.text for r in changed]), strict=True):
            conn.execute(
                """
                insert into rules (number, chapter, title, body, embedding, fingerprint)
                values (%s, %s, %s, %s, %s::vector, %s)
                on conflict (number) do update set
                  chapter = excluded.chapter, title = excluded.title, body = excluded.body,
                  embedding = excluded.embedding, fingerprint = excluded.fingerprint
                """,
                (rule.number, rule.chapter, rule.title, rule.body, str(vector), fingerprint(rule)),
            )
    conn.execute("delete from rules where number <> all(%s)", ([r.number for r in rules],))
    return len(changed)


def all_rules(conn: Connection) -> list[Rule]:
    rows = conn.execute("select number, chapter, title, body from rules order by number").fetchall()
    return [Rule(*row) for row in rows]
