import pytest

from asistente.rules import index_rules, parse_rules
from tests.conftest import RULES, FakeEmbedder

DOC = """# Reglamento
Una introducción que no es ninguna norma.

## Convivencia

### Artículo 1. Silencio
De 23:00 a 8:00
no se hace ruido.

### Artículo 2. Perros
Siempre atados.

## Piscina

### Artículo 3. Horario
De 10:00 a 21:00.
"""


def test_cada_articulo_es_una_pieza_con_su_capitulo():
    rules = parse_rules(DOC)
    assert [(r.number, r.chapter, r.title) for r in rules] == [
        (1, "Convivencia", "Silencio"),
        (2, "Convivencia", "Perros"),
        (3, "Piscina", "Horario"),
    ]
    assert rules[0].body == "De 23:00 a 8:00 no se hace ruido."


def test_no_admite_numeros_repetidos():
    with pytest.raises(ValueError, match="repetido"):
        parse_rules(DOC + "\n### Artículo 1. Otra vez\nTexto.\n")


def test_el_reglamento_de_verdad_se_lee_entero():
    rules = parse_rules(RULES.read_text(encoding="utf-8"))
    assert [r.number for r in rules] == list(range(1, 39))
    assert all(r.body and r.chapter for r in rules)


def test_solo_recalcula_lo_que_cambia(conn, tmp_path):
    document = tmp_path / "normas.md"
    document.write_text(DOC, encoding="utf-8")
    assert index_rules(conn, FakeEmbedder(), document) == 3
    assert index_rules(conn, FakeEmbedder(), document) == 0

    document.write_text(DOC.replace("Siempre atados.", "Atados y con bozal."), encoding="utf-8")
    assert index_rules(conn, FakeEmbedder(), document) == 1


def test_borra_los_articulos_que_desaparecen(conn, tmp_path):
    document = tmp_path / "normas.md"
    document.write_text(DOC, encoding="utf-8")
    index_rules(conn, FakeEmbedder(), document)
    assert conn.execute("select array_agg(number order by number) from rules").fetchone()[0] == [1, 2, 3]
