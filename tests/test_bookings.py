from datetime import date, time
from uuid import UUID, uuid4

import pytest

from asistente.bookings import BookingError

FRIDAY = date(2027, 1, 15)


def book(who, court="padel-1", day=FRIDAY, at=time(18, 0)):
    return who.resolve(UUID(who.propose_booking(court, day, at)["id"]), accept=True)


def hours(slots):
    return [f"{s.starts_at:%H:%M}" for s in slots]


def test_huecos_dentro_del_horario_y_sin_la_siesta(ana):
    assert hours(ana.free_slots("padel-1", FRIDAY)) == ["09:00", "10:30", "12:00", "13:30", "18:00", "19:30", "21:00"]
    assert hours(ana.free_slots("barbacoa", FRIDAY)) == ["17:00", "20:00"]


def test_hoy_solo_salen_las_horas_que_quedan(ana):
    assert hours(ana.free_slots("padel-1", ana.now.date()))[0] == "10:30"


def test_ni_en_el_pasado_ni_a_mas_de_catorce_dias(ana):
    with pytest.raises(BookingError, match="ya ha pasado"):
        ana.free_slots("tenis", date(2027, 1, 11))
    with pytest.raises(BookingError, match="14 días"):
        ana.free_slots("tenis", date(2027, 1, 27))


def test_proponer_no_reserva_nada(ana):
    ana.propose_booking("padel-1", FRIDAY, time(18, 0))
    assert ana.mine() == []


def test_al_confirmar_se_ocupa_la_franja(ana, luis):
    assert book(ana) == "Reserva hecha."
    assert [b["court"] for b in ana.mine()] == ["Pádel 1"]
    assert "18:00" not in hours(luis.free_slots("padel-1", FRIDAY))


def test_si_dos_proponen_la_misma_hora_se_la_queda_el_primero(ana, luis):
    de_ana = ana.propose_booking("padel-1", FRIDAY, time(18, 0))
    de_luis = luis.propose_booking("padel-1", FRIDAY, time(18, 0))
    luis.resolve(UUID(de_luis["id"]), accept=True)
    with pytest.raises(BookingError, match="se ha adelantado"):
        ana.resolve(UUID(de_ana["id"]), accept=True)


def test_una_propuesta_solo_vale_una_vez_y_para_quien_la_pidio(ana, luis):
    proposal = UUID(ana.propose_booking("padel-1", FRIDAY, time(18, 0))["id"])
    with pytest.raises(BookingError, match="caducado"):
        luis.resolve(proposal, accept=True)
    ana.resolve(proposal, accept=True)
    with pytest.raises(BookingError, match="caducado"):
        ana.resolve(proposal, accept=True)


def test_las_propuestas_caducan(ana, conn):
    proposal = UUID(ana.propose_booking("padel-1", FRIDAY, time(18, 0))["id"])
    conn.execute("update proposals set expires_at = now() - interval '1 second'")
    with pytest.raises(BookingError, match="caducado"):
        ana.resolve(proposal, accept=True)


def test_limite_de_reservas_pendientes(ana):
    pendiente = UUID(ana.propose_booking("tenis", FRIDAY, time(12, 0))["id"])
    for at in (time(9, 0), time(10, 30), time(12, 0)):
        book(ana, at=at)
    with pytest.raises(BookingError, match="3 reservas"):
        ana.propose_booking("padel-1", FRIDAY, time(18, 0))
    # También se mira al confirmar: la propuesta era anterior a las otras tres.
    with pytest.raises(BookingError, match="3 reservas"):
        ana.resolve(pendiente, accept=True)


def test_cancelar(ana, luis):
    book(ana)
    booking = ana.mine()[0]["id"]
    with pytest.raises(BookingError, match="ninguna reserva"):
        luis.propose_cancel(booking)
    assert ana.resolve(UUID(ana.propose_cancel(booking)["id"]), accept=True) == "Reserva cancelada."
    assert ana.mine() == []


def test_no_se_cancela_a_ultima_hora(ana):
    book(ana, day=ana.now.date(), at=time(13, 30))
    with pytest.raises(BookingError, match="4 horas"):
        ana.propose_cancel(ana.mine()[0]["id"])


def test_propuesta_inexistente(ana):
    with pytest.raises(BookingError):
        ana.resolve(uuid4(), accept=True)
