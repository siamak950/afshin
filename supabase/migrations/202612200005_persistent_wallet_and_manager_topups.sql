-- Persistent player wallet defaults and manager-only top-ups.
alter table public.game_profiles alter column coins set default 0;

create or replace function public.game_on_auth_user_created()
returns trigger
language plpgsql
security definer
set search_path=public,auth
as $$
declare
  uname text;
  tg_id bigint;
begin
  uname:=lower(coalesce(new.raw_user_meta_data->>'username',''));
  if uname !~ '^[a-zA-Z0-9_]{5,32}$' then
    uname:='player_'||substr(replace(new.id::text,'-',''),1,12);
  end if;
  begin
    tg_id:=nullif(new.raw_user_meta_data->>'telegram_user_id','')::bigint;
  exception when others then
    tg_id:=null;
  end;
  insert into public.game_profiles(id,username,display_name,role,status,coins,telegram_user_id)
  values(new.id,uname,coalesce(new.raw_user_meta_data->>'display_name',''),'player','active',0,tg_id)
  on conflict(id) do update set
    display_name=excluded.display_name,
    telegram_user_id=coalesce(excluded.telegram_user_id,public.game_profiles.telegram_user_id),
    updated_at=now();
  return new;
end;
$$;

create or replace function public.game_manager_credit_player(p_user uuid,p_amount bigint)
returns bigint
language plpgsql
security definer
set search_path=public
as $$
declare new_balance bigint;
begin
  if not public.game_is_manager() then
    raise exception 'not_authorized';
  end if;
  if p_amount is null or p_amount<1 or p_amount>1000000000 then
    raise exception 'invalid_amount';
  end if;
  update public.game_profiles
     set coins=coins+p_amount,updated_at=now()
   where id=p_user and role='player'
   returning coins into new_balance;
  if not found then
    raise exception 'player_not_found';
  end if;
  return new_balance;
end;
$$;

revoke all on function public.game_manager_credit_player(uuid,bigint) from public,anon;
grant execute on function public.game_manager_credit_player(uuid,bigint) to authenticated;
