create schema if not exists private;

create table if not exists private.user_line_aliases (
  line_user_id text primary key,
  user_id uuid not null references public.users(id) on delete cascade,
  created_at timestamptz not null default now()
);

alter table private.user_line_aliases enable row level security;
grant usage on schema private to service_role;
grant select, insert on private.user_line_aliases to service_role;
