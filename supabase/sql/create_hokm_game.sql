-- Four-player traditional Hokm. Virtual coins only.
-- Run once in Supabase SQL Editor after the existing game migrations.
create extension if not exists pgcrypto;

create table if not exists public.hokm_rooms (
  id uuid primary key default gen_random_uuid(),
  code text not null unique,
  owner_id uuid not null references public.game_profiles(id),
  status text not null default 'waiting' check (status in ('waiting','choosing_trump','playing','finished','cancelled')),
  entry_fee bigint not null check (entry_fee between 1 and 100000),
  target_hands int not null check (target_hands in (3,5,7)),
  pot bigint not null default 0,
  hand_no int not null default 0,
  dealer_seat int not null default 3 check (dealer_seat between 0 and 3),
  hakim_seat int,
  trump_suit text,
  turn_seat int,
  trick_no int not null default 0,
  lead_suit text,
  trick_cards jsonb not null default '[]'::jsonb,
  team1_hands int not null default 0,
  team2_hands int not null default 0,
  team1_matches int not null default 0,
  team2_matches int not null default 0,
  winner_team int,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz
);
create table if not exists public.hokm_players (
  room_id uuid not null references public.hokm_rooms(id) on delete cascade,
  user_id uuid not null references public.game_profiles(id),
  seat int not null check (seat between 0 and 3),
  team int generated always as (case when seat in (0,2) then 1 else 2 end) stored,
  connected boolean not null default true,
  last_seen timestamptz not null default now(),
  primary key(room_id,user_id),
  unique(room_id,seat)
);
create table if not exists public.hokm_private_state (
  room_id uuid primary key references public.hokm_rooms(id) on delete cascade,
  hands jsonb not null,
  deck jsonb not null default '[]'::jsonb,
  disconnect_since jsonb not null default '{}'::jsonb,
  auto_play jsonb not null default '{}'::jsonb
);
alter table public.hokm_rooms enable row level security;
alter table public.hokm_players enable row level security;
alter table public.hokm_private_state enable row level security;
revoke all on public.hokm_rooms, public.hokm_players, public.hokm_private_state from anon, authenticated;
grant select on public.hokm_rooms, public.hokm_players to authenticated;

create or replace function public.hokm_active()
returns boolean language sql stable security definer set search_path=public
as $$ select exists(select 1 from public.game_profiles where id=auth.uid() and status='active') $$;

create or replace function public.hokm_room_code()
returns text language plpgsql volatile security definer set search_path=public
as $$
declare c text;
begin
 loop
  c:=upper(substr(encode(gen_random_bytes(8),'hex'),1,8));
  exit when not exists(select 1 from public.hokm_rooms where code=c);
 end loop;
 return c;
end $$;

create or replace function public.hokm_create_room(p_entry_fee bigint,p_target_hands int)
returns jsonb language plpgsql security definer set search_path=public
as $$
declare rid uuid; c text; uid uuid:=auth.uid();
begin
 if not public.hokm_active() then raise exception 'account_not_active'; end if;
 if p_entry_fee<1 or p_entry_fee>100000 or p_target_hands not in (3,5,7) then raise exception 'invalid_room_rules'; end if;
 update public.game_profiles set coins=coins-p_entry_fee,updated_at=now()
 where id=uid and coins>=p_entry_fee;
 if not found then raise exception 'insufficient_coins'; end if;
 c:=public.hokm_room_code();
 insert into public.hokm_rooms(code,owner_id,entry_fee,target_hands,pot) values(c,uid,p_entry_fee,p_target_hands,p_entry_fee) returning id into rid;
 insert into public.hokm_players(room_id,user_id,seat) values(rid,uid,0);
 insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(uid,-p_entry_fee,'hokm_entry',rid);
 return jsonb_build_object('room_id',rid,'code',c,'seat',0);
end $$;

create or replace function public.hokm_list_rooms()
returns table(room_id uuid,code text,owner_name text,players int,entry_fee bigint,target_hands int,created_at timestamptz)
language plpgsql stable security definer set search_path=public
as $$
begin
 if not public.hokm_active() then raise exception 'account_not_active'; end if;
 return query select r.id,r.code,p.username,
   (select count(*)::int from public.hokm_players hp where hp.room_id=r.id),
   r.entry_fee,r.target_hands,r.created_at
 from public.hokm_rooms r join public.game_profiles p on p.id=r.owner_id
 where r.status='waiting' and r.created_at>now()-interval '12 hours'
 order by r.created_at;
end $$;

create or replace function public.hokm_join_room(p_code text)
returns jsonb language plpgsql security definer set search_path=public
as $$
declare r public.hokm_rooms%rowtype; uid uuid:=auth.uid(); n int; seat_no int;
begin
 if not public.hokm_active() then raise exception 'account_not_active'; end if;
 select * into r from public.hokm_rooms where code=upper(trim(p_code)) and status='waiting' for update;
 if not found then raise exception 'room_not_found_or_started'; end if;
 if exists(select 1 from public.hokm_players where room_id=r.id and user_id=uid) then
  return jsonb_build_object('room_id',r.id,'code',r.code);
 end if;
 select count(*) into n from public.hokm_players where room_id=r.id;
 if n>=4 then raise exception 'room_full'; end if;
 update public.game_profiles set coins=coins-r.entry_fee,updated_at=now()
 where id=uid and coins>=r.entry_fee;
 if not found then raise exception 'insufficient_coins'; end if;
 select coalesce(max(seat),-1)+1 into seat_no from public.hokm_players where room_id=r.id;
 insert into public.hokm_players(room_id,user_id,seat) values(r.id,uid,seat_no);
 update public.hokm_rooms set pot=pot+r.entry_fee where id=r.id;
 insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(uid,-r.entry_fee,'hokm_entry',r.id);
 return jsonb_build_object('room_id',r.id,'code',r.code,'seat',seat_no);
end $$;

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

create or replace function public.hokm_play_card(p_room uuid,p_card text)
returns jsonb language plpgsql security definer set search_path=public
as $$
declare r public.hokm_rooms%rowtype; st public.hokm_private_state%rowtype; seat_no int; h jsonb; hand jsonb; pos int; suit text; cards jsonb; lead text; n int; winseat int; winsuit text; winrank int; c jsonb; cs text; cr int; nextseat int; t1 int; t2 int; m1 int; m2 int; finished_hand boolean:=false; v_winner_team int; totalpot bigint; u record; payout bigint;
begin
 select * into r from public.hokm_rooms where id=p_room and status='playing' for update;
 if not found then raise exception 'room_not_playing'; end if;
 select seat into seat_no from public.hokm_players where room_id=p_room and user_id=auth.uid();
 if seat_no is null then raise exception 'not_room_member'; end if;
 if seat_no<>r.turn_seat then raise exception 'not_your_turn'; end if;
 if p_card !~ '^[SHDC](2|3|4|5|6|7|8|9|T|J|Q|K|A)$' then raise exception 'invalid_card'; end if;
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
   select s||v as card from unnest(array['S','H','D','C']) s cross join unnest(array['2','3','4','5','6','7','8','9','T','J','Q','K','A']) v
  ) q;
  h:='[[],[],[],[]]'::jsonb;
  for i in 1..4 loop
   for j in 1..13 loop
    idx:=(i-1)*13+j;
    h:=jsonb_set(h,array[(i-1)::text],(h->(i-1))||jsonb_build_array(deck[idx]));
   end loop;
  end loop;
  update public.hokm_private_state set hands=h,deck='[]'::jsonb where room_id=p_room;
  update public.hokm_rooms set hand_no=hand_no+1,hakim_seat=winseat,trump_suit=null,status='choosing_trump',turn_seat=winseat,team1_hands=0,team2_hands=0,trick_no=0 where id=p_room;
  return jsonb_build_object('played',p_card,'trick_complete',true,'trick_winner',winseat,'hand_winner',winner_team,'next_status','choosing_trump','next_hakim',winseat);
 end if;
 update public.hokm_private_state set hands=h where room_id=p_room;
 update public.hokm_rooms set trick_cards='[]'::jsonb,lead_suit=null,trick_no=trick_no+1,turn_seat=winseat,team1_hands=t1,team2_hands=t2 where id=p_room;
 return jsonb_build_object('played',p_card,'trick_complete',true,'trick_winner',winseat,'team1_hands',t1,'team2_hands',t2);
end $$;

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
