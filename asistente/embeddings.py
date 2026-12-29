"""Texto a vectores: frases que significan lo mismo quedan cerca aunque no compartan palabras."""

from typing import Protocol


class Embedder(Protocol):
    name: str

    def documents(self, texts: list[str]) -> list[list[float]]: ...

    def query(self, text: str) -> list[float]: ...


class LocalEmbedder:
    """Modelo pequeño que se ejecuta en el procesador, con ONNX."""

    def __init__(self, model: str) -> None:
        from fastembed import TextEmbedding  # tarda en cargar: solo si de verdad se usa

        self.name = model
        self._model = TextEmbedding(model)

    # Algunos modelos esperan un prefijo distinto para preguntas y documentos. De eso se ocupa
    # fastembed si se usa el método que toca.
    def documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.passage_embed(texts)]

    def query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()
