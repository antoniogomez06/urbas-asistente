-- Se ejecuta al arrancar. Todo es "if not exists", así que repetirlo no cambia nada.
create extension if not exists vector;
create extension if not exists unaccent;
create extension if not exists btree_gist;

-- Búsqueda en español sin distinguir tildes: "padel" encuentra "pádel".
do $$ begin
  if not exists (select 1 from pg_ts_config where cfgname = 'es') then
    create text search configuration es (copy = spanish);
    alter text search configuration es
      alter mapping for hword, hword_part, word with unaccent, spanish_stem;
  end if;
end $$;

-- Un artículo del reglamento por fila. No hay índice para los vectores: con unas decenas de filas
-- compararlos todos tarda menos de un milisegundo y no pierde ningún resultado.
create table if not exists rules (
  number int primary key,
  chapter text not null,
  title text not null,
  body text not null,
  embedding vector,
  fingerprint text not null,
  words tsvector generated always as (
    setweight(to_tsvector('es'::regconfig, title), 'A') ||
    setweight(to_tsvector('es'::regconfig, body), 'B')
  ) stored
);

create table if not exists courts (
  id text primary key,
  name text not null,
  open_time time not null,
  close_time time not null,
  slot_minutes int not null,
  quiet_from time,
  quiet_to time
);
insert into courts values
  ('padel-1',  'Pádel 1',          '09:00', '22:30', 90,  '15:00', '17:00'),
  ('padel-2',  'Pádel 2',          '09:00', '22:30', 90,  '15:00', '17:00'),
  ('tenis',    'Tenis',            '09:00', '22:00', 60,  '15:00', '17:00'),
  ('barbacoa', 'Zona de barbacoa', '17:00', '23:00', 180, null, null)
on conflict do nothing;

create table if not exists bookings (
  id bigint generated always as identity primary key,
  court_id text not null references courts,
  resident uuid not null,
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  status text not null default 'active' check (status in ('active', 'cancelled')),
  created_at timestamptz not null default now(),
  -- Dos reservas activas de la misma pista no se pueden solapar, pase lo que pase en el código.
  constraint no_overlap exclude using gist (court_id with =, tstzrange(starts_at, ends_at) with &&)
    where (status = 'active')
);

-- Lo que el modelo propone. No reserva nada hasta que el vecino pulsa el botón.
create table if not exists proposals (
  id uuid primary key default gen_random_uuid(),
  resident uuid not null,
  action text not null check (action in ('book', 'cancel')),
  court_id text not null references courts,
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  booking_id bigint references bookings,
  expires_at timestamptz not null default now() + interval '10 minutes',
  resolved_at timestamptz
);

create table if not exists messages (
  id bigint generated always as identity primary key,
  conversation uuid not null,
  resident uuid not null,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  created_at timestamptz not null default now()
);
create index if not exists messages_conversation on messages (conversation, id);
create index if not exists messages_resident on messages (resident, created_at);
