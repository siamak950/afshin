-- Enable real 2/5/10-player rooms for the Telegram Mini App.
-- Apply once in Supabase SQL Editor after the existing game migrations.

create or replace function public.game_create_room(
  p_code text, p_capacity int, p_bet bigint, p_multiplier numeric
)
returns uuid
language plpgsql security definer set search_path=public
as $$
declare rid uuid; actual_multiplier numeric(5,2);
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;
  if p_capacity not in (2,5,10) then raise exception 'invalid_capacity'; end if;
  if p_code !~ '^[A-Za-z0-9]{5,12}$' then raise exception 'invalid_room_code'; end if;
  if p_bet is distinct from 10 then raise exception 'invalid_bet'; end if;

  select gs.multiplier into actual_multiplier
    from public.game_global_settings gs where gs.id=1;
  actual_multiplier:=coalesce(actual_multiplier,4);

  insert into public.game_rooms(code,owner_id,capacity,bet,multiplier,status)
  values(upper(p_code),auth.uid(),p_capacity,10,actual_multiplier,'waiting')
  returning id into rid;

  insert into public.game_room_players(room_id,user_id)
  values(rid,auth.uid());
  return rid;
end $$;

create or replace function public.game_join_room(p_code text)
returns uuid
language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; player_count int;
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;
  select * into r from public.game_rooms
   where code=upper(trim(coalesce(p_code,''))) and status='waiting'
   for update;
  if not found then raise exception 'room_not_found_or_started'; end if;

  -- Reopening the same invitation must not count an existing member twice.
  if exists(select 1 from public.game_room_players rp
            where rp.room_id=r.id and rp.user_id=auth.uid()) then
    return r.id;
  end if;

  select count(*) into player_count
    from public.game_room_players rp where rp.room_id=r.id;
  if player_count>=r.capacity then raise exception 'room_full'; end if;

  insert into public.game_room_players(room_id,user_id)
  values(r.id,auth.uid());
  return r.id;
end $$;

-- Snapshot is safe for every room member: an outcome is included only after settlement.
create or replace function public.game_room_snapshot(p_room uuid)
returns jsonb
language plpgsql stable security definer set search_path=public
as $$
declare result jsonb;
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;
  if not exists(select 1 from public.game_room_players rp
                where rp.room_id=p_room and rp.user_id=auth.uid()) then
    raise exception 'not_room_member';
  end if;

  select jsonb_build_object(
    'room',jsonb_build_object(
      'id',r.id,'code',r.code,'owner_id',r.owner_id,
      'capacity',r.capacity,'bet',r.bet,'multiplier',r.multiplier,
      'status',r.status,'created_at',r.created_at
    ),
    'players',coalesce((
      select jsonb_agg(jsonb_build_object(
        'user_id',rp.user_id,'username',p.username,'role',p.role,
        'cup',rp.cup,'ready',rp.ready
      ) order by rp.joined_at)
      from public.game_room_players rp
      join public.game_profiles p on p.id=rp.user_id
      where rp.room_id=r.id
    ),'[]'::jsonb),
    'round',(
      select jsonb_build_object(
        'id',gr.id,'round_no',gr.round_no,'status',gr.status,
        'winning_cup',case when gr.status='settled' then gr.outcome else null end,
        'winners',case when gr.status='settled' then coalesce((
          select jsonb_agg(rp.user_id)
          from public.game_room_players rp
          where rp.room_id=r.id and rp.ready and rp.cup=gr.outcome
        ),'[]'::jsonb) else '[]'::jsonb end
      )
      from public.game_rounds gr
      where gr.room_id=r.id
      order by gr.round_no desc limit 1
    )
  ) into result
  from public.game_rooms r where r.id=p_room;

  if result is null then raise exception 'room_not_found'; end if;
  return result;
end $$;

-- Only the room creator can open the next round. Players remain in the room.
create or replace function public.game_room_next_round(p_room uuid)
returns void
language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype;
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;
  select * into r from public.game_rooms where id=p_room for update;
  if not found then raise exception 'room_not_found'; end if;
  if r.owner_id<>auth.uid() then raise exception 'not_room_owner'; end if;
  if r.status<>'finished' then raise exception 'room_not_finished'; end if;

  update public.game_room_players
     set cup=null,ready=false
   where room_id=p_room;
  update public.game_rooms
     set status='waiting',started_at=null,finished_at=null
   where id=p_room;
end $$;

-- Avoid a pgcrypto search_path dependency when opening a multiplayer round.
create or replace function public.game_start_round(p_room uuid)
returns uuid
language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; total int; ready_count int; rid uuid; result_cup int;
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;
  select * into r from public.game_rooms
   where id=p_room and status='waiting' for update;
  if not found then raise exception 'room_not_waiting'; end if;
  if r.owner_id<>auth.uid() then raise exception 'not_room_owner'; end if;

  select count(*),count(*) filter(where ready)
    into total,ready_count
    from public.game_room_players where room_id=p_room;
  if total<>r.capacity then raise exception 'room_not_full'; end if;
  if ready_count<>total then raise exception 'players_not_ready'; end if;

  result_cup:=floor(random()*10)::int;
  insert into public.game_rounds(room_id,round_no,status,seed_hash)
  values(p_room,coalesce((select max(round_no)+1 from public.game_rounds where room_id=p_room),1),
         'open',gen_random_uuid()::text)
  returning id into rid;
  insert into public.game_round_secrets(round_id,outcome) values(rid,result_cup);
  update public.game_rooms set status='playing',started_at=now() where id=p_room;
  return rid;
end $$;

revoke all on function public.game_create_room(text,int,bigint,numeric) from public,anon;
revoke all on function public.game_join_room(text) from public,anon;
revoke all on function public.game_room_snapshot(uuid) from public,anon;
revoke all on function public.game_room_next_round(uuid) from public,anon;
revoke all on function public.game_start_round(uuid) from public,anon,authenticated;
grant execute on function public.game_create_room(text,int,bigint,numeric) to authenticated;
grant execute on function public.game_join_room(text) to authenticated;
grant execute on function public.game_room_snapshot(uuid) to authenticated;
grant execute on function public.game_room_next_round(uuid) to authenticated;
grant execute on function public.game_start_round(uuid) to authenticated;
