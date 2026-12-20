-- Fix: qualify multiplier column in the solo-game RPC.
-- Run this once in Supabase SQL Editor.
create or replace function public.game_play_solo(p_cup int)
returns table(
  round_id uuid,
  winning_cup int,
  bet bigint,
  multiplier numeric,
  prize bigint,
  player_balance bigint
)
language plpgsql
security definer
set search_path=public
as $$
declare
  profile_row public.game_profiles%rowtype;
  room_id_value uuid;
  round_id_value uuid;
  code_value text;
  outcome_value int;
  multiplier_value numeric(5,2);
  prize_value bigint;
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;
  if p_cup is null or p_cup < 0 or p_cup > 4 then raise exception 'invalid_cup'; end if;

  select * into profile_row
    from public.game_profiles
   where id=auth.uid()
   for update;
  if not found then raise exception 'profile_not_found'; end if;

  select gs.multiplier into multiplier_value
    from public.game_global_settings as gs
   where gs.id=1
   for share;
  multiplier_value:=coalesce(multiplier_value,4);
  prize_value:=floor(10*multiplier_value)::bigint;

  if profile_row.coins < 10 then raise exception 'insufficient_coins'; end if;

  loop
    code_value := upper(substr(replace(gen_random_uuid()::text,'-',''),1,10));
    exit when not exists(select 1 from public.game_rooms where code=code_value);
  end loop;

  insert into public.game_rooms(code,owner_id,capacity,bet,multiplier,status)
  values(code_value,auth.uid(),1,10,multiplier_value,'waiting')
  returning id into room_id_value;

  insert into public.game_room_players(room_id,user_id,cup,ready)
  values(room_id_value,auth.uid(),p_cup,true);

  update public.game_profiles
     set coins=coins-10,updated_at=now()
   where id=auth.uid()
   returning coins into player_balance;

  insert into public.game_coin_ledger(user_id,delta,reason,reference_id)
  values(auth.uid(),-10,'game_bet',room_id_value);

  insert into public.game_rounds(room_id,round_no,status,seed_hash)
  values(room_id_value,1,'open',encode(digest(gen_random_uuid()::text,'sha256'),'hex'))
  returning id into round_id_value;

  outcome_value := floor(random()*5)::int;
  insert into public.game_round_secrets(round_id,outcome)
  values(round_id_value,outcome_value);

  update public.game_rooms set status='playing',started_at=now()
   where id=room_id_value;

  if p_cup=outcome_value then
    update public.game_profiles
       set coins=coins+prize_value,updated_at=now()
     where id=auth.uid()
     returning coins into player_balance;
    insert into public.game_coin_ledger(user_id,delta,reason,reference_id)
    values(auth.uid(),prize_value,'game_prize',room_id_value);
  else
    update public.game_piggybanks
       set balance=balance+10,updated_at=now()
     where bank_type='loss';
    insert into public.game_piggybank_ledger(bank_type,delta,player_id,actor_id,reason)
    values('loss',10,auth.uid(),auth.uid(),'game_loss');
  end if;

  update public.game_rounds
     set outcome=outcome_value,status='settled',settled_at=now()
   where id=round_id_value;
  delete from public.game_round_secrets where round_id=round_id_value;
  update public.game_rooms
     set status='finished',finished_at=now()
   where id=room_id_value;

  return query select round_id_value,outcome_value,10::bigint,multiplier_value,
                      case when p_cup=outcome_value then prize_value else 0::bigint end,
                      player_balance;
end;
$$;

revoke all on function public.game_play_solo(int) from public,anon,authenticated;
grant execute on function public.game_play_solo(int) to authenticated;
