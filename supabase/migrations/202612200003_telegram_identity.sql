-- Telegram identity mapping for the existing UUID-based Supabase Auth profiles.
-- Telegram numeric user ID is the stable external identity; username is mutable.
alter table public.game_profiles
  add column if not exists telegram_user_id bigint;

create unique index if not exists game_profiles_telegram_user_id_uidx
  on public.game_profiles(telegram_user_id)
  where telegram_user_id is not null;

create or replace function public.game_on_auth_user_created()
returns trigger language plpgsql security definer set search_path=public,auth
as $$
declare uname text; tg_id bigint;
begin
  uname := lower(coalesce(new.raw_user_meta_data->>'username',''));
  if uname !~ '^[a-zA-Z0-9_]{5,32}$' then
    uname := 'player_' || substr(replace(new.id::text,'-',''),1,12);
  end if;
  begin
    tg_id := nullif(new.raw_user_meta_data->>'telegram_user_id','')::bigint;
  exception when others then
    tg_id := null;
  end;
  insert into public.game_profiles(id,username,display_name,role,status,coins,telegram_user_id)
  values(new.id,uname,coalesce(new.raw_user_meta_data->>'display_name',''),'player','pending',100,tg_id)
  on conflict (id) do update set
    username=excluded.username,
    display_name=excluded.display_name,
    telegram_user_id=coalesce(excluded.telegram_user_id,public.game_profiles.telegram_user_id),
    updated_at=now();
  return new;
end $$;

drop trigger if exists game_auth_user_created on auth.users;
create trigger game_auth_user_created after insert on auth.users
for each row execute function public.game_on_auth_user_created();

-- No client-side role or Telegram-ID writes.
revoke update on public.game_profiles from anon, authenticated;
