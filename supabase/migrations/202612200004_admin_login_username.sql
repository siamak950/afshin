-- Allow managers to choose a separate sign-in username while keeping Telegram ID as the verified identity.
alter table public.game_profiles
  add column if not exists admin_login_username text;

create unique index if not exists game_profiles_admin_login_username_uidx
  on public.game_profiles (lower(admin_login_username))
  where admin_login_username is not null;

alter table public.game_profiles
  add constraint game_profiles_admin_login_username_format
  check (admin_login_username is null or admin_login_username ~ '^[a-z][a-z0-9_]{4,31}$');
