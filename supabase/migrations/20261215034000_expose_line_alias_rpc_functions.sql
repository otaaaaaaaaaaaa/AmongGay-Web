create or replace function public.resolve_line_user_alias(p_line_user_id text)
returns uuid
language sql
stable
security definer
set search_path = pg_catalog, private
as $$
  select user_id
  from private.user_line_aliases
  where line_user_id = p_line_user_id
  limit 1;
$$;

create or replace function public.claim_line_user_alias(
  p_line_user_id text,
  p_user_id uuid
)
returns uuid
language plpgsql
security definer
set search_path = pg_catalog, private
as $$
declare
  resolved_user_id uuid;
begin
  insert into private.user_line_aliases (line_user_id, user_id)
  values (p_line_user_id, p_user_id)
  on conflict (line_user_id) do nothing;

  select user_id into resolved_user_id
  from private.user_line_aliases
  where line_user_id = p_line_user_id;

  return resolved_user_id;
end;
$$;

revoke all on function public.resolve_line_user_alias(text) from public, anon, authenticated;
revoke all on function public.claim_line_user_alias(text, uuid) from public, anon, authenticated;
grant execute on function public.resolve_line_user_alias(text) to service_role;
grant execute on function public.claim_line_user_alias(text, uuid) to service_role;
