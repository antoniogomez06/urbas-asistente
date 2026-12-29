import json

import httpx
import pytest

from asistente.llm import LLM, LLMError


def client(handler, **kwargs) -> LLM:
    return LLM("http://modelo.test/v1", "clave", "un-modelo", transport=httpx.MockTransport(handler), wait=0, **kwargs)


def ok(message: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": message}]})


def test_manda_lo_que_toca_y_devuelve_el_mensaje():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert str(request.url) == "http://modelo.test/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer clave"
        assert (body["model"], body["reasoning_effort"]) == ("un-modelo", "low")
        return ok({"role": "assistant", "content": "Hola", "reasoning": "pienso cosas"})

    assert client(handler, extra={"reasoning_effort": "low"}).chat([], []) == {"role": "assistant", "content": "Hola"}


def test_quita_el_razonamiento_de_la_respuesta():
    reply = ok({"role": "assistant", "content": "<think>A ver, el artículo 5...</think>\n\nNo se puede [5]."})
    assert client(lambda _: reply).chat([], [])["content"] == "No se puede [5]."


def test_reintenta_una_vez_si_esta_saturado():
    replies = [httpx.Response(429), ok({"role": "assistant", "content": "Ya"})]
    assert client(lambda _: replies.pop(0)).chat([], [])["content"] == "Ya"


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(401),
        httpx.Response(503),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"choices": []}),
    ],
)
def test_cualquier_fallo_acaba_en_un_solo_tipo_de_error(reply):
    with pytest.raises(LLMError):
        client(lambda _: reply).chat([], [])


def test_sin_conexion():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no hay nadie")

    with pytest.raises(LLMError, match="ConnectError"):
        client(handler).chat([], [])
