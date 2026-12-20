-- PART 2 OF 3: Room cancellation, dealing cards and choosing trump.
-- Run this second, after PART 1 succeeds.
create or replace function public.hokm_cancel_room(p_room uuid)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.hokm_rooms%rowtype; x record;
begin
 select * into r from public.hokm_rooms where id=p_room and status='waiting' for update;
 if not found then raise exception 'room_not_waiting'; end if;
 if r.owner_id<>auth.uid() then raise exception 'not_room_owner'; end if;
 for x in select user_id from public.hokm_players where room_id=p_room loop
  update public.game_profiles set coins=coins+r.entry_fee,updated_at=now() where id=x.user_id;
  insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(x.user_id,r.entry_fee,'hokm_refund',p_room);
 end loop;
 update public.hokm_rooms set status='cancelled',finished_at=now() where id=p_room;
end $$;

create or replace function public.hokm_start_room(p_room uuid)
returns jsonb language plpgsql security definer set search_path=public
as $$
declare r public.hokm_rooms%rowtype; n int; deck text[]; h jsonb:='[[],[],[],[]]'::jsonb; d jsonb; i int; j int; k int; hakim int; remain jsonb:='[]'::jsonb;
begin
 if not public.hokm_active() then raise exception 'account_not_active'; end if;
 select * into r from public.hokm_rooms where id=p_room and status='waiting' for update;
 if not found then raise exception 'room_not_waiting'; end if;
 if r.owner_id<>auth.uid() then raise exception 'not_room_owner'; end if;
 select count(*) into n from public.hokm_players where room_id=p_room;
 if n<>4 then raise exception 'need_four_players'; end if;
 select array_agg(card order by random()) into deck from (
  select suits.s||ranks.v as card from unnest(array['S','H','D','C']) as suits(s) cross join unnest(array['2','3','4','5','6','7','8','9','T','J','Q','K','A']) as ranks(v)
 ) q;
 for i in 1..4 loop
  for j in 1..5 loop
   k:=(i-1)*5+j;
   h:=jsonb_set(h,array[(i-1)::text],(h->(i-1))||jsonb_build_array(deck[k]));
  end loop;
 end loop;
 remain:=to_jsonb(deck[21:52]);
 hakim:=floor(random()*4)::int;
 insert into public.hokm_private_state(room_id,hands,deck) values(p_room,h,remain)
 on conflict(room_id) do update set hands=excluded.hands,deck=excluded.deck,disconnect_since='{}'::jsonb,auto_play='{}'::jsonb;
 update public.hokm_rooms set status='choosing_trump',hand_no=1,dealer_seat=(r.dealer_seat+1)%4,
  hakim_seat=hakim,turn_seat=hakim,trump_suit=null,trick_no=0,lead_suit=null,trick_cards='[]'::jsonb,
  team1_hands=0,team2_hands=0,started_at=now() where id=p_room;
 return jsonb_build_object('status','choosing_trump','hakim_seat',hakim);
end $$;

create or replace function public.hokm_choose_trump(p_room uuid,p_suit text)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.hokm_rooms%rowtype; st public.hokm_private_state%rowtype; hands jsonb; i int; j int; idx int;
begin
 if p_suit not in ('S','H','D','C') then raise exception 'invalid_suit'; end if;
 select * into r from public.hokm_rooms where id=p_room and status='choosing_trump' for update;
 if not found then raise exception 'not_choosing_trump'; end if;
 if not exists(select 1 from public.hokm_players where room_id=p_room and user_id=auth.uid() and seat=r.hakim_seat) then raise exception 'not_hakim'; end if;
 select * into st from public.hokm_private_state where room_id=p_room for update;
 hands:=st.hands;
 for i in 0..3 loop
  for j in 1..8 loop
   if jsonb_array_length(st.deck)=0 then raise exception 'deck_empty'; end if;
   hands:=jsonb_set(hands,array[i::text],(hands->i)||jsonb_build_array(st.deck->0));
   st.deck:=st.deck-0;
  end loop;
 end loop;
 update public.hokm_private_state set hands=hands,deck=st.deck where room_id=p_room;
 update public.hokm_rooms set status='playing',trump_suit=p_suit,turn_seat=(r.hakim_seat+1)%4,trick_no=1 where id=p_room;
end $$;
