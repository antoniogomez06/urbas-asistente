FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app

# Las dependencias van en su propia capa: cambiar el código no obliga a instalarlas otra vez.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY asistente asistente
COPY evaluacion evaluacion
COPY normas normas
COPY sql sql

RUN useradd --create-home vecino && mkdir /modelos && chown vecino /modelos
USER vecino
ENV PATH="/app/.venv/bin:$PATH" HOST=0.0.0.0 PYTHONUNBUFFERED=1 FASTEMBED_CACHE_PATH=/modelos

EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=5m --retries=3 \
  CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/api/salud')"]
CMD ["python", "-m", "asistente"]
