import json
from datetime import date, time
from uuid import UUID

import pytest

from asistente.agent import Agent, Answer, Step, check_citations
from asistente.llm import LLMError
from asistente.rules import Rule
from asistente.tools import parse_hour
from tests.conftest import ScriptedLLM, say, use


def talk(box, llm, question="¿Puedo tender en el balcón?", history=()):
    *steps, answer = Agent(llm, "Los Almendros", max_steps=4).reply(box, list(history), question)
    assert all(isinstance(s, Step) for s in steps)
    assert isinstance(answer, Answer)
    return [s.text for s in steps], answer


def test_busca_responde_y_cita(box):
    llm = ScriptedLLM(say("No, usa los tendederos interiores [5]."))
    steps, answer = talk(box, llm)
    assert steps == ["Buscando en el reglamento"]
    assert answer.text == "No, usa los tendederos interiores [5]."
    assert [r.number for r in answer.sources] == [5]


def test_el_modelo_recibe_los_articulos_sin_tener_que_pedirlos(box):
    llm = ScriptedLLM(say("No [5]."))
    talk(box, llm)
    system, question = llm.received[0]
    assert "Hoy es martes 12 de enero" in system["content"]
    assert "sábado 16 de enero: 2027-01-16" in system["content"]
    assert question["content"].startswith("¿Puedo tender en el balcón?")
    assert "[5] Tender la ropa. La ropa se tiende" in question["content"]


def test_puede_volver_a_buscar_con_otras_palabras(box):
    llm = ScriptedLLM(use("buscar_normas", consulta="fianza sala común"), say("Son 100 euros [20]."))
    _, answer = talk(box, llm, "¿Cuánto hay que dejar?")
    assert "[20] Sala común" in llm.received[1][-1]["content"]
    assert [r.number for r in answer.sources] == [20]


def test_entiende_una_pregunta_que_sigue_el_hilo(box):
    llm = ScriptedLLM(say("Los sábados, a la 1:00 [20]."))
    history = [{"role": "user", "content": "¿A qué hora cierra la sala común?"}, say("A las 23:00 [20].")]
    talk(box, llm, "¿Y los sábados?", history)
    assert "[20] Sala común" in llm.received[0][-1]["content"]


def test_las_citas_inventadas_se_quitan(box):
    llm = ScriptedLLM(say("No se puede [5], y hay multa [99]."))
    _, answer = talk(box, llm)
    assert answer.text == "No se puede [5], y hay multa."


def test_admite_varias_formas_de_citar():
    rule = Rule(12, "", "Horario", "")
    text, cited = check_citations("Hasta las 22:30 [Art. 12] [artículo 12][3]", {12: rule})
    assert text == "Hasta las 22:30 [12] [12]"
    assert cited == [rule]


def test_reservar_deja_una_propuesta_pero_ninguna_reserva(box, ana):
    llm = ScriptedLLM(
        use("ver_huecos", pista="padel-1", fecha="2027-01-15"),
        use("proponer_reserva", pista="padel-1", fecha="2027-01-15", hora="18:00"),
        say("Te lo dejo listo para el viernes a las 18:00."),
    )
    steps, answer = talk(box, llm, "Resérvame pádel el viernes a las seis")
    assert steps == ["Buscando en el reglamento", "Mirando qué hay libre", "Preparando la reserva"]
    assert answer.proposal["court"] == "Pádel 1"
    assert answer.proposal["starts_at"] == "2027-01-15T18:00:00+01:00"
    assert ana.mine() == []


def test_entiende_la_hora_como_la_escriba_el_modelo():
    for text in ("9:00", "09:00", "09:00:00", "9", "9h", "9.00", "09:00-10:30", "a las 9:00"):
        assert parse_hour(text) == time(9, 0), text
    with pytest.raises(ValueError):
        parse_hour("por la tarde")


def test_cancelar_tambien_es_una_propuesta(box, ana):
    ana.resolve(UUID(ana.propose_booking("tenis", date(2027, 1, 15), time(12, 0))["id"]), accept=True)
    number = ana.mine()[0]["id"]
    llm = ScriptedLLM(use("proponer_cancelacion", reserva=number), say("Confírmalo aquí debajo."))
    _, answer = talk(box, llm, "Cancela lo del tenis")
    assert f"- Reserva {number}: Tenis, viernes 15 de enero a las 12:00" in llm.received[0][-1]["content"]
    assert answer.proposal["action"] == "cancel"
    assert len(ana.mine()) == 1


def test_si_se_equivoca_se_lo_explica_y_puede_rectificar(box):
    llm = ScriptedLLM(
        use("proponer_reserva", pista="padel-1", fecha="el viernes", hora="18:00"),
        use("proponer_reserva", pista="padel-1", fecha="2027-01-15", hora="17:00"),
        use("herramienta_inventada"),
        say("A las 17:00 no se puede. ¿Te va bien a las 18:00?"),
    )
    _, answer = talk(box, llm)
    errors = [json.loads(m["content"])["error"] for m in llm.received[-1] if m["role"] == "tool"]
    assert "formato" in errors[0]
    assert "no está libre" in errors[1]
    assert "No existe la herramienta" in errors[2]
    assert answer.proposal is None


def test_si_da_vueltas_se_corta(box):
    llm = ScriptedLLM(*[use("ver_huecos", pista="tenis", fecha="2027-01-15")] * 10)
    _, answer = talk(box, llm)
    assert "una cosa cada vez" in answer.text
    assert len(llm.received) == 4


def test_si_el_modelo_falla_responde_con_el_reglamento(box):
    _, answer = talk(box, ScriptedLLM(LLMError("sin cuota")))
    assert answer.text.startswith("Ahora mismo no puedo redactar")
    assert answer.sources[0].number == 5


def test_sin_modelo_solo_busca(box):
    _, answer = talk(box, None)
    assert answer.sources[0].number == 5
    assert len(answer.sources) == 3


def test_recuerda_la_conversacion(box):
    llm = ScriptedLLM(say("De nada."))
    talk(box, llm, "Gracias", history=[{"role": "user", "content": "Hola"}, {"role": "assistant", "content": "Dime"}])
    assert [m["role"] for m in llm.received[0]] == ["system", "user", "assistant", "user"]
