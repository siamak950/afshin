-- Player email login: email is the player's unique username.
-- New players are activated immediately after a successful Supabase Auth signup.
begin;

alter table public.game_profiles
  drop constraint if exists game_profiles_username_check;

alter table public.game_profiles
  add constraint game_profiles_username_check
  check (
    username ~* '^[^[:space:]@]+@[^[:space:]@]+[.][^[:space:]@]+$'
    or username ~ '^[a-zA-Z0-9_]{5,32}$'
  );

create or replace function public.game_create_profile_for_auth_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  player_email text;
begin
  player_email := lower(trim(coalesce(new.email, '')));
  if player_email = '' then
    raise exception 'A valid email is required to create a player profile';
  end if;

  insert into public.game_profiles
    (id, username, display_name, role, status, coins)
  values
    (new.id, player_email, player_email, 'player', 'active', 100)
  on conflict (id) do update
    set username = excluded.username,
        display_name = excluded.display_name,
        status = 'active',
        updated_at = now()
    where public.game_profiles.role = 'player';

  return new;
end;
$$;

drop trigger if exists on_auth_user_created_game_profile on auth.users;
create trigger on_auth_user_created_game_profile
after insert on auth.users
for each row execute function public.game_create_profile_for_auth_user();

-- Existing pending player accounts become active. Admin accounts are untouched.
update public.game_profiles
set status = 'active', updated_at = now()
where role = 'player' and status = 'pending';

commit;

    or username ~ '^[a-zA-Z0-9_]{5,32}$'
  );

create or replace function public.game_create_profile_for_auth_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  player_email text;
begin
  player_email := lower(trim(coalesce(new.email, '')));
  if player_email = '' then
    raise exception 'A valid email is required to create a player profile';
  end if;

  insert into public.game_profiles
    (id, username, display_name, role, status, coins)
  values
    (new.id, player_email, player_email, 'player', 'active', 100)
  on conflict (id) do nothing;

  return new;
end;
$$;

drop trigger if exists on_auth_user_created_game_profile on auth.users;
create trigger on_auth_user_created_game_profile
after insert on auth.users
for each row execute function public.game_create_profile_for_auth_user();

-- Existing pending player accounts become active. Admin accounts are untouched.
update public.game_profiles
set status = 'active', updated_at = now()
where role = 'player' and status = 'pending';

commit;

    or username ~ '^[a-zA-Z0-9_]{5,32}$'
  );

create or replace function public.game_create_profile_for_auth_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  player_email text;
begin
  player_email := lower(trim(coalesce(new.email, '')));
  if player_email = '' then
    raise exception 'A valid email is required to create a player profile';
  end if;

  insert into public.game_profiles
    (id, username, display_name, role, status, coins)
  values
    (new.id, player_email, player_email, 'player', 'active', 100)
  on conflict (id) do nothing;

  return new;
end;
$$;

drop trigger if exists on_auth_user_created_game_profile on auth.users;
create trigger on_auth_user_created_game_profile
after insert on auth.users
for each row execute function public.game_create_profile_for_auth_user();

-- Existing pending player accounts become active. Admin accounts are untouched.
update public.game_profiles
set status = 'active', updated_at = now()
where role = 'player' and status = 'pending';

commit;

    or username ~ '^[a-zA-Z0-9_]{5,32}$'
  );

create or replace function public.game_create_profile_for_auth_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  player_email text;
begin
  player_email := lower(trim(coalesce(new.email, '')));
  if player_email = '' then
    raise exception 'A valid email is required to create a player profile';
  end if;

  insert into public.game_profiles
    (id, username, display_name, role, status, coins)
  values
    (new.id, player_email, player_email, 'player', 'active', 100)
  on conflict (id) do nothing;

  return new;
end;
$$;

drop trigger if exists on_auth_user_created_game_profile on auth.users;
create trigger on_auth_user_created_game_profile
after insert on auth.users
for each row execute function public.game_create_profile_for_auth_user();

-- Existing pending player accounts become active. Admin accounts are untouched.
update public.game_profiles
set status = 'active', updated_at = now()
where role = 'player' and status = 'pending';

commit;
