-- One-time migration: attach the existing owner Auth account to a real email.
-- This preserves the same auth.users.id, password hash, game profile, role and coin balance.
-- Edit ONLY the two values below before running in Supabase SQL Editor.
do $$
declare
  target_username text := 'REPLACE_WITH_EXISTING_OWNER_USERNAME';
  target_email text := lower(trim('REPLACE_WITH_OWNER_EMAIL'));
  target_id uuid;
  match_count integer;
begin
  if target_username like 'REPLACE_%' or target_email like 'REPLACE_%'
     or target_email !~ '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$' then
    raise exception 'Set target_username and target_email at the top of this script first.';
  end if;

  select count(*), min(gp.id::text)::uuid
    into match_count, target_id
  from public.game_profiles gp
  where lower(gp.username) = lower(target_username)
     or (gp.role = 'owner' and lower(gp.username) = lower(target_username));

  if match_count <> 1 or target_id is null then
    raise exception 'Expected exactly one matching game profile; found %.', match_count;
  end if;

  if exists (
    select 1 from auth.users u
    where lower(u.email) = target_email and u.id <> target_id
  ) then
    raise exception 'This email is already attached to another Auth account. No changes made.';
  end if;

  if not exists (select 1 from auth.users where id = target_id) then
    raise exception 'The matching Auth user does not exist. No changes made.';
  end if;

  update auth.users
     set email = target_email,
         email_confirmed_at = coalesce(email_confirmed_at, now()),
         updated_at = now()
   where id = target_id;

  -- Keep the email identity metadata in sync when an email identity row exists.
  update auth.identities
     set identity_data = coalesce(identity_data, '{}'::jsonb)
                         || jsonb_build_object('email', target_email, 'sub', target_id::text),
         updated_at = now()
   where user_id = target_id and provider = 'email';

  raise notice 'Owner email linked successfully. Existing account ID and password were preserved.';
end $$;
