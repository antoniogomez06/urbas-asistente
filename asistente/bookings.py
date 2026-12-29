"""Reservas. Aquí no hay nada de inteligencia artificial: son las reglas de siempre."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg import Connection
from psycopg.errors import ExclusionViolation
from psycopg.rows import class_row, dict_row

DAYS_AHEAD = 14
CANCEL_HOURS = 4


class BookingError(Exception):
    """Algo que el vecino puede entender y corregir."""


@dataclass(frozen=True)
class Court:
    id: str
    name: str
    open_time: time
    close_time: time
    slot_minutes: int
    quiet_from: time | None
    quiet_to: time | None


@dataclass(frozen=True)
class Slot:
    starts_at: datetime
    ends_at: datetime


class Bookings:
    def __init__(self, conn: Connection, resident: UUID, tz: str, max_active: int, now: datetime | None = None):
        self.conn = conn
        self.resident = resident
        self.tz = ZoneInfo(tz)
        self.max_active = max_active
        self.now = now or datetime.now(self.tz)

    def courts(self) -> list[Court]:
        with self.conn.cursor(row_factory=class_row(Court)) as cur:
            return cur.execute("select * from courts order by name").fetchall()

    def court(self, court_id: str) -> Court:
        for court in self.courts():
            if court.id == court_id:
                return court
        raise BookingError(f"No existe la pista {court_id!r}")

    def slots(self, court: Court, day: date) -> list[Slot]:
        """Franjas de ese día que caben en el horario y no pisan las horas de descanso."""
        length = timedelta(minutes=court.slot_minutes)
        start = datetime.combine(day, court.open_time)
        close = datetime.combine(day, court.close_time)
        slots = []
        while start + length <= close:
            end = start + length
            quiet = court.quiet_from and start.time() < court.quiet_to and end.time() > court.quiet_from
            if not quiet:
                slots.append(Slot(start.replace(tzinfo=self.tz), end.replace(tzinfo=self.tz)))
            start = end
        return slots

    def free_slots(self, court_id: str, day: date) -> list[Slot]:
        court = self.court(court_id)
        today = self.now.date()
        if day < today:
            raise BookingError("Ese día ya ha pasado")
        if day > today + timedelta(days=DAYS_AHEAD):
            raise BookingError(f"Solo se puede reservar con {DAYS_AHEAD} días de antelación")
        slots = [s for s in self.slots(court, day) if s.starts_at > self.now]
        if not slots:
            return []
        taken = self.conn.execute(
            """select starts_at, ends_at from bookings
                where court_id = %s and status = 'active' and starts_at < %s and ends_at > %s""",
            (court_id, slots[-1].ends_at, slots[0].starts_at),
        ).fetchall()
        return [s for s in slots if not any(a < s.ends_at and b > s.starts_at for a, b in taken)]

    def mine(self) -> list[dict]:
        with self.conn.cursor(row_factory=dict_row) as cur:
            return cur.execute(
                """select b.id, b.court_id, c.name as court, b.starts_at, b.ends_at
                     from bookings b join courts c on c.id = b.court_id
                    where b.resident = %s and b.status = 'active' and b.ends_at > %s
                    order by b.starts_at""",
                (self.resident, self.now),
            ).fetchall()

    # ----- Proponer y confirmar -----

    def propose_booking(self, court_id: str, day: date, at: time) -> dict:
        slot = next((s for s in self.free_slots(court_id, day) if s.starts_at.time() == at), None)
        if slot is None:
            raise BookingError("Esa hora no está libre. Mira los huecos y ofrece otra")
        if len(self.mine()) >= self.max_active:
            raise BookingError(f"Ya tienes {self.max_active} reservas pendientes, que es el máximo")
        return self._propose("book", court_id, slot.starts_at, slot.ends_at, None)

    def propose_cancel(self, booking_id: int) -> dict:
        booking = next((b for b in self.mine() if b["id"] == booking_id), None)
        if booking is None:
            raise BookingError("No tienes ninguna reserva con ese número")
        if booking["starts_at"] - self.now < timedelta(hours=CANCEL_HOURS):
            raise BookingError(f"Solo se puede cancelar hasta {CANCEL_HOURS} horas antes")
        return self._propose("cancel", booking["court_id"], booking["starts_at"], booking["ends_at"], booking_id)

    def _propose(self, action: str, court_id: str, start: datetime, end: datetime, booking_id: int | None) -> dict:
        row = self.conn.execute(
            """insert into proposals (resident, action, court_id, starts_at, ends_at, booking_id)
               values (%s, %s, %s, %s, %s, %s) returning id""",
            (self.resident, action, court_id, start, end, booking_id),
        ).fetchone()
        return {
            "id": str(row[0]),
            "action": action,
            "court": self.court(court_id).name,
            "starts_at": start.astimezone(self.tz).isoformat(),
            "ends_at": end.astimezone(self.tz).isoformat(),
        }

    def resolve(self, proposal_id: UUID, accept: bool) -> str:
        """El vecino ha pulsado un botón. Es el único sitio donde se reserva o se cancela."""
        with self.conn.cursor(row_factory=dict_row) as cur:
            # Marcarla como resuelta y leerla en la misma orden evita que un doble clic cuente dos veces.
            p = cur.execute(
                """update proposals set resolved_at = now()
                    where id = %s and resident = %s and resolved_at is null and expires_at > now()
                returning *""",
                (proposal_id, self.resident),
            ).fetchone()
        if p is None:
            raise BookingError("Esta propuesta ha caducado. Vuelve a pedirla")
        if not accept:
            return "De acuerdo, no hago nada."
        if p["action"] == "cancel":
            self.conn.execute(
                "update bookings set status = 'cancelled' where id = %s and resident = %s",
                (p["booking_id"], self.resident),
            )
            return "Reserva cancelada."

        # Dos confirmaciones a la vez de la misma persona van en fila, para no pasarse del límite.
        self.conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(self.resident),))
        if len(self.mine()) >= self.max_active:
            raise BookingError(f"Ya tienes {self.max_active} reservas pendientes, que es el máximo")
        try:
            with self.conn.transaction():
                self.conn.execute(
                    "insert into bookings (court_id, resident, starts_at, ends_at) values (%s, %s, %s, %s)",
                    (p["court_id"], self.resident, p["starts_at"], p["ends_at"]),
                )
        except ExclusionViolation:
            raise BookingError("Alguien se ha adelantado y esa hora ya no está libre") from None
        return "Reserva hecha."
