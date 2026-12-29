"""Los tests usan una base de datos de verdad, pero ningún modelo: son rápidos y siempre dan lo mismo."""

import hashlib
import json
import os
import re
import unicodedata
from contextlib import nullcontext
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
import pytest

from asistente.bookings import Bookings
from asistente.config import ROOT
from asistente.rules import index_rules
from asistente.tools import Toolbox

DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://asistente:asistente@localhost:5433/asistente_test")
RULES = ROOT / "normas" / "los-almendros.md"
TZ = ZoneInfo("Europe/Madrid")
ANA = UUID("00000000-0000-4000-8000-00000000000a")
LUIS = UUID("00000000-0000-4000-8000-00000000000b")
TUESDAY = datetime(2027, 1, 12, 10, 0, tzinfo=TZ)


class FakeEmbedder:
    """Cuenta raíces de palabras. No entiende nada, pero es determinista y no hay que descargarlo."""

    name = "prueba"

    def documents(self, texts: list[str]) -> list[list[float]]:
        return [self.query(t) for t in texts]

    def query(self, text: str) -> list[float]:
        vector = [0.0] * 256
        plain = unicodedata.normalize("NFD", text.lower()).encode("ascii", "ignore").decode()
        for word in re.findall(r"[a-z]{4,}", plain):
            vector[int(hashlib.md5(word[:5].encode()).hexdigest(), 16) % 256] += 1
        return vector if any(vector) else [1e-6] * 256


class ScriptedLLM:
    """Un modelo que sigue un guion. Guarda lo que recibe para poder comprobarlo."""

    def __init__(self, *script: dict | Exception) -> None:
        self.script = list(script)
        self.received: list[list[dict]] = []

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        self.received.append([dict(m) for m in messages])
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def say(text: str) -> dict:
    return {"role": "assistant", "content": text}


def use(name: str, **arguments: object) -> dict:
    call = {"id": f"call-{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
    return {"role": "assistant", "tool_calls": [call]}


@pytest.fixture(scope="session")
def database() -> str:
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute("drop schema public cascade; create schema public")
        conn.execute((ROOT / "sql" / "esquema.sql").read_text(encoding="utf-8"))
        index_rules(conn, FakeEmbedder(), RULES)
    return DATABASE_URL


@pytest.fixture
def conn(database: str):
    """Cada test deshace lo que ha hecho."""
    with psycopg.connect(database) as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def ana(conn) -> Bookings:
    return Bookings(conn, ANA, "Europe/Madrid", 3, now=TUESDAY)


@pytest.fixture
def luis(conn) -> Bookings:
    return Bookings(conn, LUIS, "Europe/Madrid", 3, now=TUESDAY)


@pytest.fixture
def box(conn, ana) -> Toolbox:
    return Toolbox(connect=lambda: nullcontext(conn), bookings=lambda _: ana, embedder=FakeEmbedder(), now=TUESDAY)
