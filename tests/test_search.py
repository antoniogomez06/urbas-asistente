from asistente.search import by_words, fuse, search
from tests.conftest import FakeEmbedder


def test_no_importan_las_tildes_ni_las_palabras_que_sobran(conn):
    assert by_words(conn, "cuanto cuesta un tendido electrico para cargar el coche")[0] == 24
    assert by_words(conn, "¿Hay que poner fianza para la sala común?")[0] == 20


def test_sin_palabras_utiles_no_encuentra_nada(conn):
    assert by_words(conn, "¿y esto de aquí?") == []


def test_fusion_gana_quien_sale_bien_en_las_dos_listas():
    assert fuse([1, 2, 3], [2, 4, 1])[0] == 2
    assert fuse([], [7, 8]) == [7, 8]


def test_devuelve_articulos_completos_y_en_orden(conn):
    found = search(conn, FakeEmbedder(), "¿Puedo colgar la ropa en el balcón?", limit=3)
    assert found[0].number == 5
    assert "tendederos" in found[0].body
    assert len(found) == 3
