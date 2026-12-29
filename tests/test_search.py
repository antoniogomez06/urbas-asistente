import pytest

from asistente.search import search
from evaluacion.buscar import fuse, score
from tests.conftest import FakeEmbedder


@pytest.mark.parametrize(
    ("question", "article"),
    [
        ("¿Puedo colgar la ropa en el balcón?", 5),
        ("cuanta fianza hay que dejar en la sala comun", 20),
        ("lavar el coche en el garaje", 26),
    ],
)
def test_lo_mas_parecido_sale_primero(conn, question, article):
    assert search(conn, FakeEmbedder(), question)[0].number == article


def test_devuelve_articulos_completos(conn):
    found = search(conn, FakeEmbedder(), "¿Puedo colgar la ropa en el balcón?", limit=3)
    assert len(found) == 3
    assert "tendederos" in found[0].body
    assert found[0].chapter == "Convivencia"


def test_las_medidas_de_la_evaluacion():
    assert score([([5, 1], [5]), ([2, 3, 5], [5]), ([1], [9])]) == (1 / 3, 2 / 3, pytest.approx((1 + 1 / 3) / 3))
    assert fuse([1, 2, 3], [2, 4, 1])[0] == 2
