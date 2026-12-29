"""Llamadas al modelo de lenguaje, por HTTP y sin depender de la librería de ningún proveedor."""

import re
import time

import httpx

# Algunos modelos escriben su razonamiento dentro de la respuesta. Al vecino no le sirve.
THINKING = re.compile(r"<think>.*?(</think>|$)", re.DOTALL)


class LLMError(Exception):
    pass


class LLM:
    def __init__(
        self,
        url: str,
        key: str,
        model: str,
        extra: dict | None = None,
        timeout: float = 60,
        transport: httpx.BaseTransport | None = None,
        wait: float = 1.5,
    ) -> None:
        self.model = model
        self.extra = extra or {}
        self.wait = wait
        self._http = httpx.Client(
            base_url=url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {key or 'sin-clave'}"},
            timeout=timeout,
            transport=transport,
        )

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        """Devuelve el mensaje del modelo: un texto, o las herramientas que quiere usar."""
        payload = {"model": self.model, "messages": messages, "tools": tools, "temperature": 0.2, **self.extra}
        for last_try in (False, True):
            try:
                response = self._http.post("chat/completions", json=payload)
            except httpx.HTTPError as error:
                raise LLMError(f"No se ha podido hablar con el modelo: {type(error).__name__}") from error
            # Saturado o caído un momento: se espera y se prueba una vez más.
            if response.status_code in (429, 500, 502, 503) and not last_try:
                time.sleep(self.wait)
                continue
            break
        if response.is_error:
            raise LLMError(f"El modelo ha respondido con un error {response.status_code}")
        try:
            message = response.json()["choices"][0]["message"]
        except (ValueError, LookupError, TypeError) as error:
            raise LLMError("El modelo ha devuelto algo que no se entiende") from error
        message["content"] = THINKING.sub("", message.get("content") or "").strip()
        # Las llamadas a herramientas se devuelven tal cual en la vuelta siguiente: algunos
        # proveedores meten dentro datos suyos que luego exigen.
        return {k: message[k] for k in ("role", "content", "tool_calls") if message.get(k)}
