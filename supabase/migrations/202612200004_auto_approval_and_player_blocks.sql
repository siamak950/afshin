-- Automatic player approval and manager-controlled temporary/permanent blocking.
alter table public.game_profiles add column if not exists suspended_until timestamptz;
update public.game_profiles set status='active',updated_at=now() where role='player' and status='pending';

create or replace function public.game_on_auth_user_created()
returns trigger language plpgsql security definer set search_path=public,auth
as $$
declare uname text; tg_id bigint;
begin
 uname:=lower(coalesce(new.raw_user_meta_data->>'username',''));
 if uname !~ '^[a-zA-Z0-9_]{5,32}$' then uname:='player_'||substr(replace(new.id::text,'-',''),1,12); end if;
 begin tg_id:=nullif(new.raw_user_meta_data->>'telegram_user_id','')::bigint; exception when others then tg_id:=null; end;
 insert into public.game_profiles(id,username,display_name,role,status,coins,telegram_user_id)
 values(new.id,uname,coalesce(new.raw_user_meta_data->>'display_name',''),'player','active',100,tg_id)
 on conflict(id) do update set username=excluded.username,display_name=excluded.display_name,
 telegram_user_id=coalesce(excluded.telegram_user_id,public.game_profiles.telegram_user_id),updated_at=now();
 return new;
end $$;

create or replace function public.game_manager_set_player_access(p_user uuid,p_action text,p_until timestamptz default null)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 if p_action not in ('active','temp','perm') then raise exception 'invalid_action'; end if;
 if p_user=auth.uid() then raise exception 'cannot_change_own_access'; end if;
 if p_action='active' then
  update public.game_profiles set status='active',suspended_until=null,updated_at=now() where id=p_user and role='player';
 elsif p_action='temp' then
  if p_until is null or p_until<=now() or p_until>now()+interval '365 days' then raise exception 'invalid_suspend_until'; end if;
  update public.game_profiles set status='suspended',suspended_until=p_until,updated_at=now() where id=p_user and role='player';
 else
  update public.game_profiles set status='suspended',suspended_until=null,updated_at=now() where id=p_user and role='player';
 end if;
 if not found then raise exception 'player_not_found'; end if;
end $$;
revoke all on function public.game_manager_set_player_access(uuid,text,timestamptz) from public,anon;
grant execute on function public.game_manager_set_player_access(uuid,text,timestamptz) to authenticated;
