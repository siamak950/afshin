-- PART 3 OF 3: Card play, private state, heartbeat and permissions.
-- Run this third, after PART 2 succeeds.
create or replace function public.hokm_play_card(p_room uuid,p_card text)
returns jsonb language plpgsql security definer set search_path=public
as $
declare r public.hokm_rooms%rowtype; st public.hokm_private_state%rowtype; seat_no int; h jsonb; hand jsonb; pos int; suit text; cards jsonb; lead text; n int; winseat int; winsuit text; winrank int; c jsonb; cs text; cr int; nextseat int; t1 int; t2 int; m1 int; m2 int; i int; j int; idx int; deck text[]; v_bot_seat int; finished_hand boolean:=false; v_winner_team int; totalpot bigint; u record; payout bigint;
begin
 select * into r from public.hokm_rooms where id=p_room and status='playing' for update;
 if not found then raise exception 'room_not_playing'; end if;
 v_bot_seat:=nullif(current_setting('app.hokm_bot_seat',true),'')::int;
 if v_bot_seat is not null then
  if not exists(select 1 from public.hokm_players where room_id=p_room and user_id=auth.uid()) then raise exception 'not_room_member'; end if;
  if v_bot_seat<>r.turn_seat or not exists(select 1 from public.hokm_bot_seats where room_id=p_room and seat=v_bot_seat) then raise exception 'invalid_bot_turn'; end if;
  seat_no:=v_bot_seat;
 else
  select seat into seat_no from public.hokm_players where room_id=p_room and user_id=auth.uid();
  if seat_no is null then raise exception 'not_room_member'; end if;
  if seat_no<>r.turn_seat then raise exception 'not_your_turn'; end if;
 end if;
 if p_card !~ '^[SHDC](2|3|4|5|6|7|8|9|T|J|Q|K|A)

create or replace function public.hokm_get_state(p_room uuid)
returns jsonb language plpgsql stable security definer set search_path=public
as $
declare r public.hokm_rooms%rowtype; seat_no int; st public.hokm_private_state%rowtype; players jsonb;
begin
 if not public.hokm_active() then raise exception 'account_not_active'; end if;
 select * into r from public.hokm_rooms where id=p_room;
 if not found then raise exception 'room_not_found'; end if;
 select seat into seat_no from public.hokm_players where room_id=p_room and user_id=auth.uid();
 if seat_no is null then raise exception 'not_room_member'; end if;
 select * into st from public.hokm_private_state where room_id=p_room;
 select coalesce(jsonb_agg(x.player order by x.seat),'[]'::jsonb) into players
 from (
  select hp.seat,jsonb_build_object('seat',hp.seat,'username',gp.username,'team',hp.team,'connected',hp.connected,'is_bot',false) as player
  from public.hokm_players hp join public.game_profiles gp on gp.id=hp.user_id
  where hp.room_id=p_room
  union all
  select bs.seat,jsonb_build_object('seat',bs.seat,'username',coalesce(bs.bot_name,'ربات '|| (bs.seat+1)::text),'team',case when bs.seat%2=0 then 1 else 2 end,'connected',true,'is_bot',true) as player
  from public.hokm_bot_seats bs
  where bs.room_id=p_room
 ) x;
 return jsonb_build_object('room',jsonb_build_object('id',r.id,'code',r.code,'status',r.status,'entry_fee',r.entry_fee,'target_hands',r.target_hands,'pot',r.pot,'hand_no',r.hand_no,'hakim_seat',r.hakim_seat,'trump_suit',r.trump_suit,'turn_seat',r.turn_seat,'trick_no',r.trick_no,'lead_suit',r.lead_suit,'trick_cards',r.trick_cards,'team1_hands',r.team1_hands,'team2_hands',r.team2_hands,'team1_matches',r.team1_matches,'team2_matches',r.team2_matches,'winner_team',r.winner_team),
 'players',players,'my_seat',seat_no,'my_hand',coalesce(st.hands->seat_no,'[]'::jsonb));
end $;

create or replace function public.hokm_heartbeat(p_room uuid)
returns void language plpgsql security definer set search_path=public
as $$
begin
 update public.hokm_players set connected=true,last_seen=now()
 where room_id=p_room and user_id=auth.uid();
 if not found then raise exception 'not_room_member'; end if;
end $$;

revoke all on function public.hokm_active() from public,anon;
revoke all on function public.hokm_room_code() from public,anon;
revoke all on function public.hokm_create_room(bigint,int) from public,anon;
revoke all on function public.hokm_list_rooms() from public,anon;
revoke all on function public.hokm_join_room(text) from public,anon;
revoke all on function public.hokm_cancel_room(uuid) from public,anon;
revoke all on function public.hokm_start_room(uuid) from public,anon;
revoke all on function public.hokm_choose_trump(uuid,text) from public,anon;
revoke all on function public.hokm_play_card(uuid,text) from public,anon;
revoke all on function public.hokm_get_state(uuid) from public,anon;
revoke all on function public.hokm_heartbeat(uuid) from public,anon;
grant execute on function public.hokm_create_room(bigint,int),public.hokm_list_rooms(),public.hokm_join_room(text),public.hokm_cancel_room(uuid),public.hokm_start_room(uuid),public.hokm_choose_trump(uuid,text),public.hokm_play_card(uuid,text),public.hokm_get_state(uuid),public.hokm_heartbeat(uuid) to authenticated;
 then raise exception 'invalid_card'; end if;
 select * into st from public.hokm_private_state where room_id=p_room for update;
 h:=st.hands; hand:=h->seat_no; pos:=-1;
 for n in 0..jsonb_array_length(hand)-1 loop if hand->>n=p_card then pos:=n; exit; end if; end loop;
 if pos<0 then raise exception 'card_not_in_hand'; end if;
 cards:=r.trick_cards; lead:=r.lead_suit;
 if lead is not null and left(p_card,1)<>lead and exists(select 1 from jsonb_array_elements_text(hand) as hc(card) where left(hc.card,1)=lead) then raise exception 'must_follow_suit'; end if;
 h:=jsonb_set(h,array[seat_no::text],hand- pos);
 cards:=cards||jsonb_build_array(jsonb_build_object('seat',seat_no,'card',p_card));
 if lead is null then lead:=left(p_card,1); end if;
 if jsonb_array_length(cards)<4 then
  update public.hokm_private_state set hands=h where room_id=p_room;
  update public.hokm_rooms set trick_cards=cards,lead_suit=lead,turn_seat=(seat_no+1)%4 where id=p_room;
  return jsonb_build_object('played',p_card,'next_seat',(seat_no+1)%4,'trick_complete',false);
 end if;
 winseat:=-1; winsuit:=''; winrank:=-1;
 for c in select value from jsonb_array_elements(cards) loop
  cs:=c->>'card'; cr:=case substring(cs from 2) when '2' then 2 when '3' then 3 when '4' then 4 when '5' then 5 when '6' then 6 when '7' then 7 when '8' then 8 when '9' then 9 when 'T' then 10 when 'J' then 11 when 'Q' then 12 when 'K' then 13 else 14 end;
  if left(cs,1)=r.trump_suit then
   if winsuit<>r.trump_suit or cr>winrank then winseat:=(c->>'seat')::int;winsuit:=r.trump_suit;winrank:=cr;end if;
  elsif winsuit<>r.trump_suit and left(cs,1)=lead and cr>winrank then
   winseat:=(c->>'seat')::int;winsuit:=lead;winrank:=cr;
  end if;
 end loop;
 t1:=r.team1_hands; t2:=r.team2_hands;
 if winseat in (0,2) then t1:=t1+1; else t2:=t2+1; end if;
 if t1=7 or t2=7 then
  v_winner_team:=case when t1=7 then 1 else 2 end;
  finished_hand:=true;
 end if;
 if finished_hand then
  m1:=r.team1_matches; m2:=r.team2_matches;
  if v_winner_team=1 then m1:=m1+1; else m2:=m2+1; end if;
  update public.hokm_rooms set team1_hands=t1,team2_hands=t2,team1_matches=m1,team2_matches=m2,trick_cards='[]'::jsonb,lead_suit=null,
   trick_no=0,turn_seat=winseat where id=p_room;
  update public.hokm_private_state set hands=h where room_id=p_room;
  if m1>=r.target_hands or m2>=r.target_hands then
   totalpot:=r.pot;
   for u in select user_id from public.hokm_players where room_id=p_room and team=v_winner_team loop
    payout:=totalpot/2;
    update public.game_profiles set coins=coins+payout,updated_at=now() where id=u.user_id;
    insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(u.user_id,payout,'hokm_prize',p_room);
   end loop;
   update public.hokm_rooms set status='finished',winner_team=v_winner_team,finished_at=now() where id=p_room;
   return jsonb_build_object('played',p_card,'trick_complete',true,'trick_winner',winseat,'hand_winner',v_winner_team,'match_winner',v_winner_team,'payout_each',totalpot/2);
  end if;
  -- New hand starts with a fresh shuffled deck. The previous hand's winner leads.
  select array_agg(card order by random()) into deck from (
   select suits.s||ranks.v as card from unnest(array['S','H','D','C']) as suits(s) cross join unnest(array['2','3','4','5','6','7','8','9','T','J','Q','K','A']) as ranks(v)
  ) q;
  h:='[[],[],[],[]]'::jsonb;
  for i in 1..4 loop
   for j in 1..5 loop
    idx:=(i-1)*5+j;
    h:=jsonb_set(h,array[(i-1)::text],(h->(i-1))||jsonb_build_array(deck[idx]));
   end loop;
  end loop;
  update public.hokm_private_state set hands=h,deck=to_jsonb(deck[21:52]) where room_id=p_room;
  update public.hokm_rooms set hand_no=hand_no+1,hakim_seat=winseat,trump_suit=null,status='choosing_trump',turn_seat=winseat,team1_hands=0,team2_hands=0,trick_no=0 where id=p_room;
  return jsonb_build_object('played',p_card,'trick_complete',true,'trick_winner',winseat,'hand_winner',v_winner_team,'next_status','choosing_trump','next_hakim',winseat);
 end if;
 update public.hokm_private_state set hands=h where room_id=p_room;
 update public.hokm_rooms set trick_cards='[]'::jsonb,lead_suit=null,trick_no=trick_no+1,turn_seat=winseat,team1_hands=t1,team2_hands=t2 where id=p_room;
 return jsonb_build_object('played',p_card,'trick_complete',true,'trick_winner',winseat,'team1_hands',t1,'team2_hands',t2);
end $;

create or replace function public.hokm_get_state(p_room uuid)
returns jsonb language plpgsql stable security definer set search_path=public
as $$
declare r public.hokm_rooms%rowtype; seat_no int; st public.hokm_private_state%rowtype; players jsonb;
begin
 if not public.hokm_active() then raise exception 'account_not_active'; end if;
 select * into r from public.hokm_rooms where id=p_room;
 if not found then raise exception 'room_not_found'; end if;
 select seat into seat_no from public.hokm_players where room_id=p_room and user_id=auth.uid();
 if seat_no is null then raise exception 'not_room_member'; end if;
 select * into st from public.hokm_private_state where room_id=p_room;
 select coalesce(jsonb_agg(jsonb_build_object('seat',hp.seat,'username',gp.username,'team',hp.team,'connected',hp.connected) order by hp.seat),'[]'::jsonb)
 into players from public.hokm_players hp join public.game_profiles gp on gp.id=hp.user_id where hp.room_id=p_room;
 return jsonb_build_object('room',jsonb_build_object('id',r.id,'code',r.code,'status',r.status,'entry_fee',r.entry_fee,'target_hands',r.target_hands,'pot',r.pot,'hand_no',r.hand_no,'hakim_seat',r.hakim_seat,'trump_suit',r.trump_suit,'turn_seat',r.turn_seat,'trick_no',r.trick_no,'lead_suit',r.lead_suit,'trick_cards',r.trick_cards,'team1_hands',r.team1_hands,'team2_hands',r.team2_hands,'team1_matches',r.team1_matches,'team2_matches',r.team2_matches,'winner_team',r.winner_team),
 'players',players,'my_seat',seat_no,'my_hand',coalesce(st.hands->seat_no,'[]'::jsonb));
end $$;

create or replace function public.hokm_heartbeat(p_room uuid)
returns void language plpgsql security definer set search_path=public
as $$
begin
 update public.hokm_players set connected=true,last_seen=now()
 where room_id=p_room and user_id=auth.uid();
 if not found then raise exception 'not_room_member'; end if;
end $$;

revoke all on function public.hokm_active() from public,anon;
revoke all on function public.hokm_room_code() from public,anon;
revoke all on function public.hokm_create_room(bigint,int) from public,anon;
revoke all on function public.hokm_list_rooms() from public,anon;
revoke all on function public.hokm_join_room(text) from public,anon;
revoke all on function public.hokm_cancel_room(uuid) from public,anon;
revoke all on function public.hokm_start_room(uuid) from public,anon;
revoke all on function public.hokm_choose_trump(uuid,text) from public,anon;
revoke all on function public.hokm_play_card(uuid,text) from public,anon;
revoke all on function public.hokm_get_state(uuid) from public,anon;
revoke all on function public.hokm_heartbeat(uuid) from public,anon;
grant execute on function public.hokm_create_room(bigint,int),public.hokm_list_rooms(),public.hokm_join_room(text),public.hokm_cancel_room(uuid),public.hokm_start_room(uuid),public.hokm_choose_trump(uuid,text),public.hokm_play_card(uuid,text),public.hokm_get_state(uuid),public.hokm_heartbeat(uuid) to authenticated;

-- Bot orchestration: any authenticated room member may trigger bot turns.
create or replace function public.hokm_bot_choose_trump(p_room uuid)
returns jsonb language plpgsql security definer set search_path=public
as $function$
declare
 r public.hokm_rooms%rowtype;
 st public.hokm_private_state%rowtype;
 v_hands jsonb;
 v_suit text;
 i integer;
 j integer;
begin
 select * into r from public.hokm_rooms where id=p_room and status='choosing_trump' for update;
 if not found then raise exception 'room_not_choosing_trump'; end if;
 if not exists(select 1 from public.hokm_players where room_id=p_room and user_id=auth.uid()) then raise exception 'not_room_member'; end if;
 if not exists(select 1 from public.hokm_bot_seats where room_id=p_room and seat=r.hakim_seat) then raise exception 'hakim_is_not_bot'; end if;
 select * into st from public.hokm_private_state where room_id=p_room for update;
 v_hands:=st.hands;
 v_suit:=(array['S','H','D','C'])[1+floor(random()*4)::integer];
 for i in 0..3 loop
  for j in 1..8 loop
   if jsonb_array_length(st.deck)=0 then raise exception 'deck_empty'; end if;
   v_hands:=jsonb_set(v_hands,array[i::text],(v_hands->i)||jsonb_build_array(st.deck->0));
   st.deck:=st.deck-0;
  end loop;
 end loop;
 update public.hokm_private_state ps set hands=v_hands,deck=st.deck where ps.room_id=p_room;
 update public.hokm_rooms set status='playing',trump_suit=v_suit,turn_seat=(r.hakim_seat+1)%4,trick_no=1 where id=p_room;
 return jsonb_build_object('status','playing','trump_suit',v_suit);
end;
$function$;

create or replace function public.hokm_bot_play(p_room uuid)
returns jsonb language plpgsql security definer set search_path=public
as $function$
declare
 r public.hokm_rooms%rowtype;
 v_card text;
 v_result jsonb;
begin
 select * into r from public.hokm_rooms where id=p_room and status='playing' for update;
 if not found then raise exception 'room_not_playing'; end if;
 if not exists(select 1 from public.hokm_players where room_id=p_room and user_id=auth.uid()) then raise exception 'not_room_member'; end if;
 if not exists(select 1 from public.hokm_bot_seats where room_id=p_room and seat=r.turn_seat) then raise exception 'not_bot_turn'; end if;
 v_card:=public.hokm_bot_pick_card(p_room);
 perform set_config('app.hokm_bot_seat',r.turn_seat::text,true);
 v_result:=public.hokm_play_card(p_room,v_card);
 return v_result;
end;
$function$;

create or replace function public.hokm_bot_auto(p_room uuid)
returns jsonb language plpgsql security definer set search_path=public
as $function$
declare
 r public.hokm_rooms%rowtype;
begin
 select * into r from public.hokm_rooms where id=p_room for update;
 if not found then raise exception 'room_not_found'; end if;
 if not exists(select 1 from public.hokm_players where room_id=p_room and user_id=auth.uid()) then raise exception 'not_room_member'; end if;
 if r.status='choosing_trump' then
  if not exists(select 1 from public.hokm_bot_seats where room_id=p_room and seat=r.hakim_seat) then
   return jsonb_build_object('action','waiting_for_human_trump');
  end if;
  perform public.hokm_bot_choose_trump(p_room);
  return jsonb_build_object('action','trump_chosen');
 end if;
 if r.status='playing' then
  if not exists(select 1 from public.hokm_bot_seats where room_id=p_room and seat=r.turn_seat) then
   return jsonb_build_object('action','waiting_for_human_turn');
  end if;
  return public.hokm_bot_play(p_room);
 end if;
 return jsonb_build_object('status',r.status);
end;
$function$;
