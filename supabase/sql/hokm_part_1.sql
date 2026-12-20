-- PART 1 OF 3: Hokm tables and room creation/joining.
-- Run this first in Supabase SQL Editor.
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
