"""La web: sirve la página y una API pequeña para hablar con el asistente."""

import json
import logging
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from asistente.agent import Agent, Answer, Step
from asistente.bookings import BookingError, Bookings
from asistente.config import ROOT, Settings
from asistente.embeddings import Embedder, LocalEmbedder
from asistente.llm import LLM
from asistente.rules import all_rules, index_rules
from asistente.tools import Toolbox

HISTORY = 8  # mensajes anteriores que se le recuerdan al modelo

Resident = Annotated[UUID | None, Cookie(alias="vecino")]


class ChatIn(BaseModel):
    conversation: UUID
    message: str = Field(min_length=1, max_length=500)


class DecisionIn(BaseModel):
    accept: bool


def create_app(settings: Settings | None = None, embedder: Embedder | None = None, llm: LLM | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.embedder = embedder or LocalEmbedder(settings.embedding_model)
        model = llm
        if model is None and settings.llm_url:
            model = LLM(
                settings.llm_url, settings.llm_key, settings.llm_model, settings.llm_extra, settings.llm_timeout
            )
        app.state.agent = Agent(model, settings.community, settings.max_steps)
        with ConnectionPool(settings.database_url, min_size=1, max_size=8, timeout=20) as pool:
            with pool.connection() as conn:
                conn.execute((ROOT / "sql" / "esquema.sql").read_text(encoding="utf-8"))
                changed = index_rules(conn, app.state.embedder, settings.rules_file)
                logging.info("reglamento al día, %s artículos nuevos o cambiados", changed)
            app.state.pool = pool
            yield

    app = FastAPI(title="Asistente de Urbas", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)

    def bookings(conn: Connection, resident: UUID) -> Bookings:
        return Bookings(conn, resident, settings.timezone, settings.max_active_bookings)

    def known(resident: UUID | None) -> UUID:
        if resident is None:
            raise HTTPException(401, "Recarga la página para empezar")
        return resident

    @app.get("/api/inicio")
    def start(response: Response, request: Request, resident: Resident = None) -> dict:
        """Cada navegador es un vecino distinto. En Urbas vendría de la sesión de verdad."""
        if resident is None:
            resident = uuid4()
            secure = request.url.scheme == "https"
            response.set_cookie(
                "vecino", str(resident), max_age=30 * 86400, httponly=True, samesite="lax", secure=secure
            )
        with app.state.pool.connection() as conn:
            return {
                "community": settings.community,
                "writes": app.state.agent.llm is not None,
                "rules": [asdict(r) for r in all_rules(conn)],
                "bookings": _bookings(bookings(conn, resident)),
            }

    @app.post("/api/chat")
    def chat(data: ChatIn, resident: Resident = None) -> StreamingResponse:
        who = known(resident)
        with app.state.pool.connection() as conn:
            (recent,) = conn.execute(
                """select count(*) from messages
                    where resident = %s and role = 'user' and created_at > now() - interval '1 hour'""",
                (who,),
            ).fetchone()
            if recent >= settings.messages_per_hour:
                raise HTTPException(429, "Has hecho muchas preguntas seguidas. Prueba dentro de un rato.")
        return StreamingResponse(
            _events(data, who), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
        )

    def _events(data: ChatIn, who: UUID) -> Iterator[str]:
        """Va contando por dónde va, y al final manda la respuesta (Server-Sent Events)."""
        try:
            box = Toolbox(
                connect=app.state.pool.connection,
                bookings=lambda conn: bookings(conn, who),
                embedder=app.state.embedder,
                now=datetime.now(ZoneInfo(settings.timezone)),
            )
            for event in app.state.agent.reply(box, _history(data, who), data.message):
                match event:
                    case Step(text):
                        yield _sse("step", {"text": text})
                    case Answer(text, sources, proposal):
                        _save(data, who, text)
                        yield _sse(
                            "answer", {"text": text, "sources": [asdict(r) for r in sources], "proposal": proposal}
                        )
        except Exception:
            logging.exception("fallo al responder")
            yield _sse("error", {"text": "Ha fallado algo por nuestra parte. Vuelve a intentarlo."})

    def _history(data: ChatIn, who: UUID) -> list[dict]:
        with app.state.pool.connection() as conn:
            rows = conn.execute(
                """select role, content from messages
                    where conversation = %s and resident = %s order by id desc limit %s""",
                (data.conversation, who, HISTORY),
            ).fetchall()
        return [{"role": role, "content": content} for role, content in reversed(rows)]

    def _save(data: ChatIn, who: UUID, answer: str) -> None:
        with app.state.pool.connection() as conn:
            for role, content in (("user", data.message), ("assistant", answer)):
                conn.execute(
                    "insert into messages (conversation, resident, role, content) values (%s, %s, %s, %s)",
                    (data.conversation, who, role, content),
                )

    @app.post("/api/propuestas/{proposal}")
    def decide(proposal: UUID, data: DecisionIn, resident: Resident = None) -> dict:
        who = known(resident)
        with app.state.pool.connection() as conn:
            mine = bookings(conn, who)
            try:
                text = mine.resolve(proposal, data.accept)
            except BookingError as error:
                raise HTTPException(409, str(error)) from None
            return {"text": text, "bookings": _bookings(mine)}

    @app.get("/api/salud")
    def health() -> dict:
        with app.state.pool.connection() as conn:
            conn.execute("select 1")
        return {"ok": True}

    app.mount("/", StaticFiles(directory=ROOT / "asistente" / "static", html=True))
    return app


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _bookings(service: Bookings) -> list[dict]:
    return [
        {"id": b["id"], "court": b["court"], "starts_at": b["starts_at"].astimezone(service.tz).isoformat()}
        for b in service.mine()
    ]
