import json

from asistente.agent import Agent, Answer, Step, check_citations
from asistente.llm import LLMError
from asistente.rules import Rule
from tests.conftest import ScriptedLLM, say, use


def talk(box, llm, question="¿Puedo tender en el balcón?", history=()):
    *steps, answer = Agent(llm, "Los Almendros", max_steps=4).reply(box, list(history), question)
    assert all(isinstance(s, Step) for s in steps)
    assert isinstance(answer, Answer)
    return [s.text for s in steps], answer


def test_busca_responde_y_cita(box):
    llm = ScriptedLLM(
        use("buscar_normas", consulta="tender ropa balcón"), say("No, usa los tendederos interiores [5].")
    )
    steps, answer = talk(box, llm)
    assert steps == ["Buscando en el reglamento"]
    assert answer.text == "No, usa los tendederos interiores [5]."
    assert [r.number for r in answer.sources] == [5]


def test_el_modelo_recibe_el_articulo_y_la_fecha(box):
    llm = ScriptedLLM(use("buscar_normas", consulta="tender ropa balcón"), say("No [5]."))
    talk(box, llm)
    system, tool = llm.received[0][0]["content"], llm.received[1][-1]
    assert "Hoy es martes 12 de enero" in system
    assert "sábado 16 de enero: 2027-01-16" in system
    assert tool["role"] == "tool"
    assert "tendederos" in tool["content"]


def test_las_citas_inventadas_se_quitan(box):
    llm = ScriptedLLM(use("buscar_normas", consulta="tender ropa balcón"), say("No se puede [5], y hay multa [99]."))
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
    assert steps == ["Mirando qué hay libre", "Preparando la reserva"]
    assert answer.proposal["court"] == "Pádel 1"
    assert answer.proposal["starts_at"] == "2027-01-15T18:00:00+01:00"
    assert ana.mine() == []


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
    llm = ScriptedLLM(*[use("mis_reservas")] * 10)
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
