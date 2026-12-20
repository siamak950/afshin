-- Secure server-side game lifecycle. Virtual points only.
-- Apply after 202612200001_game_online_backend.sql.
create extension if not exists pgcrypto;

create table if not exists public.game_round_secrets (
  round_id uuid primary key references public.game_rounds(id) on delete cascade,
  outcome int not null check (outcome between 0 and 9),
  created_at timestamptz not null default now()
);
alter table public.game_round_secrets enable row level security;
revoke all on public.game_round_secrets from anon, authenticated;

-- Do not expose the outcome before the round has settled.
drop policy if exists "active users see rounds" on public.game_rounds;
create policy "participants see settled rounds or own room rounds"
on public.game_rounds for select to authenticated
using (
  public.game_is_active()
  and (
    status <> 'open'
    or exists (
      select 1 from public.game_room_players rp
      where rp.room_id=game_rounds.room_id and rp.user_id=auth.uid()
    )
    or public.game_is_manager()
  )
);

-- Auth signup creates a pending player profile. The client cannot choose a role or balance.
create or replace function public.game_on_auth_user_created()
returns trigger language plpgsql security definer set search_path=public,auth
as $$
declare uname text;
begin
  uname := lower(coalesce(new.raw_user_meta_data->>'username',''));
  if uname !~ '^[a-zA-Z0-9_]{5,32}$' then
    uname := 'player_' || substr(replace(new.id::text,'-',''),1,12);
  end if;
  insert into public.game_profiles(id,username,display_name,role,status,coins)
  values(new.id,uname,coalesce(new.raw_user_meta_data->>'display_name',''),'player','pending',100)
  on conflict (id) do nothing;
  return new;
end $$;
drop trigger if exists game_auth_user_created on auth.users;
create trigger game_auth_user_created after insert on auth.users
for each row execute function public.game_on_auth_user_created();

-- Safe username lookup / profile bootstrap is intentionally not an RPC:
-- Auth metadata is validated by the trigger and role/balance are server-owned.

create or replace function public.game_create_room(p_code text, p_capacity int, p_bet bigint, p_multiplier numeric)
returns uuid language plpgsql security definer set search_path=public
as $$
declare rid uuid; uname text;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_capacity not in (1,2,5,10) then raise exception 'invalid_capacity'; end if;
 if p_bet<1 or p_bet>10000 or p_multiplier<1 or p_multiplier>100 then raise exception 'invalid_game_rules'; end if;
 if p_code !~ '^[A-Za-z0-9]{5,12}$' then raise exception 'invalid_room_code'; end if;
 insert into public.game_rooms(code,owner_id,capacity,bet,multiplier)
 values(p_code,auth.uid(),p_capacity,p_bet,p_multiplier) returning id into rid;
 insert into public.game_room_players(room_id,user_id) values(rid,auth.uid());
 return rid;
end $$;

create or replace function public.game_join_room(p_code text)
returns uuid language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; cnt int;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select * into r from public.game_rooms where code=p_code and status='waiting' for update;
 if not found then raise exception 'room_not_found_or_started'; end if;
 select count(*) into cnt from public.game_room_players where room_id=r.id;
 if cnt>=r.capacity then raise exception 'room_full'; end if;
 insert into public.game_room_players(room_id,user_id)
 values(r.id,auth.uid()) on conflict do nothing;
 return r.id;
end $$;

create or replace function public.game_submit_bet(p_room uuid, p_cup int)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; p public.game_room_players%rowtype;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_cup<0 or p_cup>9 then raise exception 'invalid_cup'; end if;
 select * into r from public.game_rooms where id=p_room and status='waiting' for update;
 if not found then raise exception 'room_not_waiting'; end if;
 select * into p from public.game_room_players where room_id=p_room and user_id=auth.uid() for update;
 if not found then raise exception 'not_room_member'; end if;
 if p.ready then raise exception 'already_submitted'; end if;
 update public.game_profiles set coins=coins-r.bet,updated_at=now()
 where id=auth.uid() and coins>=r.bet;
 if not found then raise exception 'insufficient_coins'; end if;
 update public.game_room_players set cup=p_cup,ready=true where room_id=p_room and user_id=auth.uid();
 insert into public.game_coin_ledger(user_id,delta,reason,reference_id)
 values(auth.uid(),-r.bet,'game_bet',p_room);
end $$;

create or replace function public.game_start_round(p_room uuid)
returns uuid language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; total int; ready_count int; rid uuid; result_cup int;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select * into r from public.game_rooms where id=p_room and status='waiting' for update;
 if not found then raise exception 'room_not_waiting'; end if;
 if r.owner_id<>auth.uid() and not public.game_is_manager() then raise exception 'not_room_owner'; end if;
 select count(*),count(*) filter(where ready) into total,ready_count
 from public.game_room_players where room_id=p_room;
 if total<>r.capacity or ready_count<>total then raise exception 'players_not_ready'; end if;
 result_cup := floor(random()*10)::int;
 insert into public.game_rounds(room_id,round_no,status,seed_hash)
 values(p_room,coalesce((select max(round_no)+1 from public.game_rounds where room_id=p_room),1),'open',
        encode(digest(gen_random_uuid()::text,'sha256'),'hex'))
 returning id into rid;
 insert into public.game_round_secrets(round_id,outcome) values(rid,result_cup);
 update public.game_rooms set status='playing',started_at=now() where id=p_room;
 return rid;
end $$;

create or replace function public.game_finish_round(p_room uuid)
returns table(round_id uuid, winning_cup int, winners uuid[])
language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; rr public.game_rounds%rowtype; outcome_value int; prize bigint; winner_ids uuid[];
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select * into r from public.game_rooms where id=p_room and status='playing' for update;
 if not found then raise exception 'room_not_playing'; end if;
 if r.owner_id<>auth.uid() and not public.game_is_manager() then raise exception 'not_room_owner'; end if;
 select * into rr from public.game_rounds where room_id=p_room and status='open' order by round_no desc limit 1 for update;
 if not found then raise exception 'open_round_not_found'; end if;
 select s.outcome into outcome_value from public.game_round_secrets s where s.round_id=rr.id;
 if outcome_value is null then raise exception 'round_secret_missing'; end if;
 select coalesce(array_agg(user_id),'{}'::uuid[]) into winner_ids
 from public.game_room_players where room_id=p_room and ready and cup=outcome_value;
 prize:=floor(r.bet*r.multiplier);
 if cardinality(winner_ids)>0 then
   update public.game_profiles set coins=coins+prize,updated_at=now() where id=any(winner_ids);
   insert into public.game_coin_ledger(user_id,delta,reason,reference_id)
   select unnest(winner_ids),prize,'game_prize',p_room;
 end if;
 update public.game_rounds set outcome=outcome_value,status='settled',settled_at=now() where id=rr.id;
 delete from public.game_round_secrets where round_id=rr.id;
 update public.game_rooms set status='finished',finished_at=now() where id=p_room;
 return query select rr.id,outcome_value,winner_ids;
end $$;

create or replace function public.game_manager_create_manager(p_user uuid)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not exists(select 1 from public.game_profiles where id=auth.uid() and role='owner' and status='active') then
   raise exception 'owner_only';
 end if;
 update public.game_profiles set role='manager',status='active',updated_at=now()
 where id=p_user and role='player' and status='active';
 if not found then raise exception 'active_player_not_found'; end if;
end $$;

create or replace function public.game_send_room_message(p_room uuid,p_body text)
returns bigint language plpgsql security definer set search_path=public
as $$
declare mid bigint;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if length(trim(p_body)) not between 1 and 500 then raise exception 'invalid_message'; end if;
 if not exists(select 1 from public.game_room_players where room_id=p_room and user_id=auth.uid()) then
   raise exception 'not_room_member';
 end if;
 insert into public.game_chat_messages(room_id,sender_id,body)
 values(p_room,auth.uid(),trim(p_body)) returning id into mid;
 return mid;
end $$;

-- Remove default PUBLIC execution from every privileged RPC, then grant only authenticated users.
revoke all on function public.game_manager_review_profile(uuid,boolean) from public, anon;
revoke all on function public.game_manager_review_coin_request(uuid,boolean) from public, anon;
-- Disable legacy RPCs: the old settle function accepted caller-supplied winners/outcome.
revoke all on function public.game_place_bet(uuid,int) from public, anon, authenticated;
revoke all on function public.game_settle_round(uuid,int,uuid[]) from public, anon, authenticated;
revoke all on function public.game_manager_review_profile(uuid,boolean) from authenticated;
revoke all on function public.game_manager_review_coin_request(uuid,boolean) from authenticated;
revoke all on function public.game_create_room(text,int,bigint,numeric) from public, anon;
revoke all on function public.game_join_room(text) from public, anon;
revoke all on function public.game_submit_bet(uuid,int) from public, anon;
revoke all on function public.game_start_round(uuid) from public, anon;
revoke all on function public.game_finish_round(uuid) from public, anon;
revoke all on function public.game_manager_create_manager(uuid) from public, anon;
revoke all on function public.game_send_room_message(uuid,text) from public, anon;
grant execute on function public.game_manager_review_profile(uuid,boolean) to authenticated;
grant execute on function public.game_manager_review_coin_request(uuid,boolean) to authenticated;
grant execute on function public.game_create_room(text,int,bigint,numeric) to authenticated;
grant execute on function public.game_join_room(text) to authenticated;
grant execute on function public.game_submit_bet(uuid,int) to authenticated;
grant execute on function public.game_start_round(uuid) to authenticated;
grant execute on function public.game_finish_round(uuid) to authenticated;
grant execute on function public.game_manager_create_manager(uuid) to authenticated;
grant execute on function public.game_send_room_message(uuid,text) to authenticated;

-- Prevent clients from mutating game-critical tables directly.
revoke insert, update, delete on public.game_rooms from anon, authenticated;
revoke insert, update, delete on public.game_room_players from anon, authenticated;
revoke insert, update, delete on public.game_rounds from anon, authenticated;
revoke insert, update, delete on public.game_chat_messages from anon, authenticated;
revoke insert, update, delete on public.game_coin_ledger from anon, authenticated;
