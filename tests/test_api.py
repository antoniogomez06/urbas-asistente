"""De punta a punta, desde la petición del navegador hasta la base de datos."""

import json
from datetime import datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from asistente.api import create_app
from asistente.config import Settings
from tests.conftest import TZ, FakeEmbedder, ScriptedLLM, say, use


@pytest.fixture
def app_with(database):
    def build(*script, **settings):
        options = Settings(_env_file=None, database_url=database, **settings)
        return TestClient(create_app(options, FakeEmbedder(), ScriptedLLM(*script) if script else None))

    yield build
    with psycopg.connect(database) as conn:
        conn.execute("truncate bookings, proposals, messages cascade")


def ask(client, message="Hola", conversation=None):
    response = client.post("/api/chat", json={"conversation": str(conversation or uuid4()), "message": message})
    if response.status_code != 200:
        return response
    events = [block.split("\ndata: ") for block in response.text.strip().split("\n\n")]
    return [(name.removeprefix("event: "), json.loads(data)) for name, data in events]


def test_reservar_desde_el_chat(app_with):
    day = (datetime.now(TZ) + timedelta(days=3)).date().isoformat()
    script = (
        use("proponer_reserva", pista="tenis", fecha=day, hora="19:00"),
        say("Lo tienes debajo, solo falta que confirmes."),
    )
    with app_with(*script) as client:
        assert client.get("/api/inicio").json()["bookings"] == []
        events = ask(client, "Tenis dentro de tres días a las siete")
        assert [name for name, _ in events] == ["step", "step", "answer"]
        proposal = events[-1][1]["proposal"]["id"]
        assert client.get("/api/inicio").json()["bookings"] == []

        done = client.post(f"/api/propuestas/{proposal}", json={"accept": True}).json()
        assert done["text"] == "Reserva hecha."
        assert done["bookings"][0]["starts_at"].startswith(f"{day}T19:00")
        assert client.post(f"/api/propuestas/{proposal}", json={"accept": True}).status_code == 409


def test_un_vecino_no_ve_ni_confirma_lo_de_otro(app_with, database):
    day = (datetime.now(TZ) + timedelta(days=3)).date().isoformat()
    with app_with(use("proponer_reserva", pista="tenis", fecha=day, hora="19:00"), say("Listo.")) as client:
        client.get("/api/inicio")
        proposal = ask(client)[-1][1]["proposal"]["id"]
        client.cookies.clear()
        client.get("/api/inicio")
        assert client.post(f"/api/propuestas/{proposal}", json={"accept": True}).status_code == 409


def test_sin_modelo_configurado_sigue_siendo_util(app_with):
    with app_with() as client:
        assert client.get("/api/inicio").json()["writes"] is False
        name, answer = ask(client, "¿Puedo lavar el coche en el garaje?")[-1]
        assert name == "answer"
        assert 26 in [r["number"] for r in answer["sources"]]


def test_limite_de_mensajes(app_with):
    with app_with(say("Uno"), say("Dos"), messages_per_hour=2) as client:
        client.get("/api/inicio")
        ask(client)
        ask(client)
        assert ask(client).status_code == 429


def test_peticiones_mal_hechas(app_with):
    with app_with(say("Hola")) as client:
        assert ask(client).status_code == 401  # todavía no tiene cookie
        client.get("/api/inicio")
        assert ask(client, "").status_code == 422
        assert ask(client, "a" * 501).status_code == 422


def test_un_fallo_inesperado_no_deja_al_vecino_esperando(app_with):
    with app_with(RuntimeError("ups")) as client:
        client.get("/api/inicio")
        assert ask(client)[-1][0] == "error"
