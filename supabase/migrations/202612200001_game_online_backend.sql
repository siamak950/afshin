-- Liivan-o-Toop online backend: Supabase migration
-- Virtual points only. No cash deposits, withdrawals, or cash value.
create extension if not exists pgcrypto;

create table if not exists public.game_profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  username text not null unique check (username ~ '^[a-zA-Z0-9_]{5,32}$'),
  display_name text not null default '',
  role text not null default 'player' check (role in ('player','manager','owner')),
  status text not null default 'pending' check (status in ('pending','active','rejected','suspended')),
  coins bigint not null default 100 check (coins >= 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.game_rooms (
  id uuid primary key default gen_random_uuid(),
  code text not null unique,
  owner_id uuid not null references public.game_profiles(id),
  capacity int not null check (capacity in (1,2,5,10)),
  status text not null default 'waiting' check (status in ('waiting','playing','finished','cancelled')),
  bet bigint not null default 10 check (bet > 0),
  multiplier numeric(8,2) not null default 2 check (multiplier >= 1),
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz
);

create table if not exists public.game_room_players (
  room_id uuid not null references public.game_rooms(id) on delete cascade,
  user_id uuid not null references public.game_profiles(id) on delete cascade,
  cup int check (cup between 0 and 9),
  ready boolean not null default false,
  joined_at timestamptz not null default now(),
  primary key(room_id,user_id)
);

create table if not exists public.game_rounds (
  id uuid primary key default gen_random_uuid(),
  room_id uuid not null references public.game_rooms(id) on delete cascade,
  round_no int not null,
  outcome int check (outcome between 0 and 9),
  status text not null default 'open' check (status in ('open','settled','void')),
  seed_hash text,
  created_at timestamptz not null default now(),
  settled_at timestamptz,
  unique(room_id,round_no)
);

create table if not exists public.game_chat_messages (
  id bigint generated always as identity primary key,
  room_id uuid references public.game_rooms(id) on delete cascade,
  sender_id uuid not null references public.game_profiles(id) on delete cascade,
  body text not null check (char_length(body) between 1 and 500),
  created_at timestamptz not null default now()
);

create table if not exists public.game_coin_ledger (
  id bigint generated always as identity primary key,
  user_id uuid not null references public.game_profiles(id) on delete cascade,
  delta bigint not null check (delta <> 0),
  reason text not null,
  reference_id uuid,
  created_at timestamptz not null default now()
);

create table if not exists public.game_coin_requests (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.game_profiles(id) on delete cascade,
  amount bigint not null check (amount between 1 and 100000),
  note text not null default '',
  status text not null default 'pending' check (status in ('pending','approved','rejected')),
  reviewed_by uuid references public.game_profiles(id),
  created_at timestamptz not null default now(),
  reviewed_at timestamptz
);

create table if not exists public.game_direct_messages (
  id bigint generated always as identity primary key,
  sender_id uuid not null references public.game_profiles(id) on delete cascade,
  recipient_id uuid not null references public.game_profiles(id) on delete cascade,
  body text not null check (char_length(body) between 1 and 1000),
  created_at timestamptz not null default now()
);

create or replace function public.game_is_manager()
returns boolean language sql stable security definer set search_path=public
as $$ select exists(select 1 from public.game_profiles p where p.id=auth.uid() and p.role in ('manager','owner') and p.status='active') $$;

create or replace function public.game_is_active()
returns boolean language sql stable security definer set search_path=public
as $$ select exists(select 1 from public.game_profiles p where p.id=auth.uid() and p.status='active') $$;

alter table public.game_profiles enable row level security;
alter table public.game_rooms enable row level security;
alter table public.game_room_players enable row level security;
alter table public.game_rounds enable row level security;
alter table public.game_chat_messages enable row level security;
alter table public.game_coin_ledger enable row level security;
alter table public.game_coin_requests enable row level security;
alter table public.game_direct_messages enable row level security;

drop policy if exists "profiles visible to active users" on public.game_profiles;
create policy "profiles visible to active users" on public.game_profiles for select to authenticated using (public.game_is_active() and (status='active' or id=auth.uid() or public.game_is_manager()));
drop policy if exists "profile self insert pending" on public.game_profiles;
create policy "profile self insert pending" on public.game_profiles for insert to authenticated with check (id=auth.uid() and role='player' and status='pending' and coins=100);
drop policy if exists "profile self update limited" on public.game_profiles;
create policy "profile self update limited" on public.game_profiles for update to authenticated using (id=auth.uid() and status='active') with check (id=auth.uid() and role='player' and status='active' and coins >= 0);
drop policy if exists "managers update profiles" on public.game_profiles;
create policy "managers update profiles" on public.game_profiles for update to authenticated using (public.game_is_manager()) with check (public.game_is_manager());

drop policy if exists "active users see rooms" on public.game_rooms;
create policy "active users see rooms" on public.game_rooms for select to authenticated using (public.game_is_active());
drop policy if exists "active users create rooms" on public.game_rooms;
create policy "active users create rooms" on public.game_rooms for insert to authenticated with check (public.game_is_active() and owner_id=auth.uid());
drop policy if exists "owner or manager update room" on public.game_rooms;
create policy "owner or manager update room" on public.game_rooms for update to authenticated using (owner_id=auth.uid() or public.game_is_manager()) with check (owner_id=auth.uid() or public.game_is_manager());

drop policy if exists "active users see room players" on public.game_room_players;
create policy "active users see room players" on public.game_room_players for select to authenticated using (public.game_is_active());
drop policy if exists "join self" on public.game_room_players;
create policy "join self" on public.game_room_players for insert to authenticated with check (user_id=auth.uid() and public.game_is_active());
drop policy if exists "update own readiness" on public.game_room_players;
create policy "update own readiness" on public.game_room_players for update to authenticated using (user_id=auth.uid() or public.game_is_manager()) with check (user_id=auth.uid() or public.game_is_manager());

drop policy if exists "active users see rounds" on public.game_rounds;
create policy "active users see rounds" on public.game_rounds for select to authenticated using (public.game_is_active());
drop policy if exists "room participants read chat" on public.game_chat_messages;
create policy "room participants read chat" on public.game_chat_messages for select to authenticated using (public.game_is_active() and (public.game_is_manager() or exists(select 1 from public.game_room_players rp where rp.room_id=game_chat_messages.room_id and rp.user_id=auth.uid())));
drop policy if exists "room participants send chat" on public.game_chat_messages;
create policy "room participants send chat" on public.game_chat_messages for insert to authenticated with check (sender_id=auth.uid() and public.game_is_active() and char_length(body)<=500 and exists(select 1 from public.game_room_players rp where rp.room_id=game_chat_messages.room_id and rp.user_id=auth.uid()));

drop policy if exists "own ledger read" on public.game_coin_ledger;
create policy "own ledger read" on public.game_coin_ledger for select to authenticated using (user_id=auth.uid() or public.game_is_manager());
drop policy if exists "own requests read" on public.game_coin_requests;
create policy "own requests read" on public.game_coin_requests for select to authenticated using (user_id=auth.uid() or public.game_is_manager());
drop policy if exists "request coins" on public.game_coin_requests;
create policy "request coins" on public.game_coin_requests for insert to authenticated with check (user_id=auth.uid() and public.game_is_active() and status='pending' and reviewed_by is null);
drop policy if exists "managers review requests" on public.game_coin_requests;
create policy "managers review requests" on public.game_coin_requests for update to authenticated using (public.game_is_manager()) with check (public.game_is_manager());

drop policy if exists "private messages read" on public.game_direct_messages;
create policy "private messages read" on public.game_direct_messages for select to authenticated using (sender_id=auth.uid() or recipient_id=auth.uid() or public.game_is_manager());
drop policy if exists "send private messages" on public.game_direct_messages;
create policy "send private messages" on public.game_direct_messages for insert to authenticated with check (sender_id=auth.uid() and public.game_is_active());

create or replace function public.game_manager_review_profile(p_user uuid, p_approve boolean)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 update public.game_profiles set status=case when p_approve then 'active' else 'rejected' end, updated_at=now()
 where id=p_user and role='player' and status='pending';
 if not found then raise exception 'pending_player_not_found'; end if;
end $$;

create or replace function public.game_manager_review_coin_request(p_request uuid, p_approve boolean)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_coin_requests%rowtype;
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 select * into r from public.game_coin_requests where id=p_request and status='pending' for update;
 if not found then raise exception 'pending_request_not_found'; end if;
 update public.game_coin_requests set status=case when p_approve then 'approved' else 'rejected' end, reviewed_by=auth.uid(), reviewed_at=now() where id=p_request;
 if p_approve then
   update public.game_profiles set coins=coins+r.amount, updated_at=now() where id=r.user_id;
   insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(r.user_id,r.amount,'manager_coin_grant',r.id);
 end if;
end $$;

create or replace function public.game_place_bet(p_room uuid, p_cup int)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; p public.game_room_players%rowtype;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_cup<0 or p_cup>9 then raise exception 'invalid_cup'; end if;
 select * into r from public.game_rooms where id=p_room and status='waiting' for update;
 if not found then raise exception 'room_not_open'; end if;
 select * into p from public.game_room_players where room_id=p_room and user_id=auth.uid() for update;
 if not found then raise exception 'not_room_member'; end if;
 if p.ready then raise exception 'already_ready'; end if;
 update public.game_profiles set coins=coins-r.bet,updated_at=now() where id=auth.uid() and coins>=r.bet;
 if not found then raise exception 'insufficient_coins'; end if;
 update public.game_room_players set cup=p_cup,ready=true where room_id=p_room and user_id=auth.uid();
 insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(auth.uid(),-r.bet,'game_bet',p_room);
end $$;

create or replace function public.game_settle_round(p_room uuid, p_outcome int, p_winners uuid[])
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_rooms%rowtype; w uuid; prize bigint;
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 if p_outcome<0 or p_outcome>9 then raise exception 'invalid_outcome'; end if;
 select * into r from public.game_rooms where id=p_room and status='playing' for update;
 if not found then raise exception 'room_not_playing'; end if;
 prize:=floor(r.bet*r.multiplier);
 foreach w in array coalesce(p_winners,'{}'::uuid[]) loop
   if exists(select 1 from public.game_room_players where room_id=p_room and user_id=w and cup=p_outcome and ready) then
     update public.game_profiles set coins=coins+prize,updated_at=now() where id=w;
     insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(w,prize,'game_prize',p_room);
   end if;
 end loop;
 update public.game_rounds set outcome=p_outcome,status='settled',settled_at=now() where room_id=p_room and status='open';
 update public.game_rooms set status='finished',finished_at=now() where id=p_room;
end $$;

grant execute on function public.game_manager_review_profile(uuid,boolean) to authenticated;
grant execute on function public.game_manager_review_coin_request(uuid,boolean) to authenticated;
grant execute on function public.game_place_bet(uuid,int) to authenticated;
grant execute on function public.game_settle_round(uuid,int,uuid[]) to authenticated;

do $$ begin
 alter publication supabase_realtime add table public.game_room_players;
exception when duplicate_object then null; when undefined_object then null; end $$;
do $$ begin
 alter publication supabase_realtime add table public.game_chat_messages;
exception when duplicate_object then null; when undefined_object then null; end $$;
do $$ begin
 alter publication supabase_realtime add table public.game_rooms;
exception when duplicate_object then null; when undefined_object then null; end $$;
