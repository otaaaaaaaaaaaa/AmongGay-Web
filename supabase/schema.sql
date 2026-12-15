-- AmongGay-Web dedicated Supabase schema
-- Run only in the NEW Web-version Supabase project.
create extension if not exists pgcrypto;

create table if not exists public.users (
  id uuid primary key default gen_random_uuid(),
  line_user_id text not null unique,
  display_name text not null default 'プレイヤー',
  picture_url text,
  is_admin boolean not null default false,
  created_at timestamptz not null default now(),
  last_login_at timestamptz
);

-- Private mapping for explicitly linked LINE identities.
create schema if not exists private;
create table if not exists private.user_line_aliases (
  line_user_id text primary key,
  user_id uuid not null references public.users(id) on delete cascade,
  created_at timestamptz not null default now()
);
alter table private.user_line_aliases enable row level security;
grant usage on schema private to service_role;
grant select, insert on private.user_line_aliases to service_role;

create table if not exists public.rooms (
  id uuid primary key default gen_random_uuid(),
  room_code varchar(6) not null unique,
  owner_id uuid not null references public.users(id),
  status text not null default 'waiting' check (status in ('waiting','running','finished','closed')),
  max_players integer not null default 10 check (max_players between 3 and 20),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.room_members (
  id uuid primary key default gen_random_uuid(),
  room_id uuid not null references public.rooms(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  member_role text not null default 'member' check (member_role in ('owner','member','spectator')),
  joined_at timestamptz not null default now(),
  unique(room_id,user_id)
);

create table if not exists public.task_catalog (
  id uuid primary key default gen_random_uuid(),
  name text not null unique,
  enabled boolean not null default true,
  created_at timestamptz not null default now()
);

create table if not exists public.game_sessions (
  id uuid primary key default gen_random_uuid(),
  room_id uuid not null unique references public.rooms(id) on delete cascade,
  status text not null default 'waiting' check (status in ('waiting','running','finished')),
  phase text not null default 'waiting',
  imposter_count integer not null default 1,
  total_tasks integer not null default 0,
  completed_tasks integer not null default 0,
  meeting_end_at timestamptz,
  sabotage_text text,
  sabotage_end_at timestamptz,
  kill_target_user_id uuid references public.users(id),
  kill_actor_user_id uuid references public.users(id),
  kill_notify_at timestamptz,
  updated_at timestamptz not null default now()
);

create table if not exists public.players (
  id uuid primary key default gen_random_uuid(),
  room_id uuid not null references public.rooms(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  display_name text not null,
  role text not null check (role in ('crew','imposter')),
  alive boolean not null default true,
  tasks jsonb not null default '[]'::jsonb,
  completed_tasks integer not null default 0,
  vote uuid references public.users(id),
  created_at timestamptz not null default now(),
  unique(room_id,user_id)
);

create table if not exists public.game_events (
  id bigint generated always as identity primary key,
  room_id uuid not null references public.rooms(id) on delete cascade,
  event_type text not null default 'info',
  message text not null,
  created_at timestamptz not null default now()
);

create index if not exists idx_rooms_status_created on public.rooms(status,created_at desc);
create index if not exists idx_room_members_room on public.room_members(room_id);
create index if not exists idx_room_members_user on public.room_members(user_id);
create index if not exists idx_players_room on public.players(room_id);
create index if not exists idx_game_events_room_created on public.game_events(room_id,created_at desc);
create index if not exists idx_game_sessions_timers on public.game_sessions(status,meeting_end_at,sabotage_end_at,kill_notify_at);

-- The application accesses Supabase only from FastAPI using the service-role key.
-- Keep RLS enabled and never expose the service-role key to the browser.
alter table public.users enable row level security;
alter table public.rooms enable row level security;
alter table public.room_members enable row level security;
alter table public.task_catalog enable row level security;
alter table public.game_sessions enable row level security;
alter table public.players enable row level security;
alter table public.game_events enable row level security;

-- No anon/authenticated policies are intentionally created.
-- Backend service-role access bypasses RLS.
