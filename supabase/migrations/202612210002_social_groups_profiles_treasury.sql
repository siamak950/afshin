-- ARENA PLAY social groups, editable profiles and group treasury
begin;

alter table public.game_profiles
  add column if not exists avatar_url text,
  add column if not exists bio text not null default '',
  add column if not exists profile_updated_at timestamptz not null default now();

create table if not exists public.game_follows (
  follower_id uuid not null references public.game_profiles(id) on delete cascade,
  followed_id uuid not null references public.game_profiles(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (follower_id, followed_id),
  check (follower_id <> followed_id)
);

create table if not exists public.game_groups (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(name) between 3 and 50),
  description text not null default '' check (char_length(description) <= 500),
  owner_id uuid not null references public.game_profiles(id),
  visibility text not null default 'public' check (visibility in ('public','followers')),
  avatar_url text,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.game_group_members (
  group_id uuid not null references public.game_groups(id) on delete cascade,
  user_id uuid not null references public.game_profiles(id) on delete cascade,
  member_role text not null default 'member' check (member_role in ('owner','moderator','member')),
  muted_until timestamptz,
  joined_at timestamptz not null default now(),
  primary key (group_id,user_id)
);

create table if not exists public.game_group_messages (
  id bigint generated always as identity primary key,
  group_id uuid not null references public.game_groups(id) on delete cascade,
  sender_id uuid not null references public.game_profiles(id) on delete cascade,
  body text not null check (char_length(body) between 1 and 1000),
  created_at timestamptz not null default now()
);

create table if not exists public.game_group_invites (
  id uuid primary key default gen_random_uuid(),
  group_id uuid not null references public.game_groups(id) on delete cascade,
  invited_user_id uuid not null references public.game_profiles(id) on delete cascade,
  invited_by uuid not null references public.game_profiles(id),
  status text not null default 'pending' check (status in ('pending','accepted','declined','revoked')),
  created_at timestamptz not null default now(),
  unique(group_id,invited_user_id)
);

create table if not exists public.game_group_coin_requests (
  id uuid primary key default gen_random_uuid(),
  group_id uuid not null references public.game_groups(id) on delete cascade,
  requester_id uuid not null references public.game_profiles(id) on delete cascade,
  amount bigint not null check (amount between 1 and 1000000),
  note text not null default '' check (char_length(note) <= 300),
  status text not null default 'pending' check (status in ('pending','paid','rejected')),
  handled_by uuid references public.game_profiles(id),
  created_at timestamptz not null default now(),
  handled_at timestamptz
);

create table if not exists public.game_group_coin_ledger (
  id bigint generated always as identity primary key,
  group_id uuid not null references public.game_groups(id) on delete cascade,
  actor_id uuid not null references public.game_profiles(id),
  recipient_id uuid references public.game_profiles(id),
  delta bigint not null check (delta <> 0),
  entry_type text not null check (entry_type in ('donation','payout','refund','adjustment')),
  note text not null default '',
  created_at timestamptz not null default now()
);

create table if not exists public.game_group_treasuries (
  group_id uuid primary key references public.game_groups(id) on delete cascade,
  balance bigint not null default 0 check (balance >= 0),
  updated_at timestamptz not null default now()
);

create table if not exists public.game_group_game_invites (
  id uuid primary key default gen_random_uuid(),
  group_id uuid not null references public.game_groups(id) on delete cascade,
  inviter_id uuid not null references public.game_profiles(id),
  game_key text not null check (game_key in ('cups','hokm','mench','backgammon','dice')),
  room_id uuid,
  note text not null default '',
  created_at timestamptz not null default now()
);

create table if not exists public.game_spectators (
  room_id uuid not null references public.game_rooms(id) on delete cascade,
  user_id uuid not null references public.game_profiles(id) on delete cascade,
  joined_at timestamptz not null default now(),
  primary key(room_id,user_id)
);

create or replace function public.game_profile_update_allowed(p_id uuid,p_role text,p_status text,p_coins bigint)
returns boolean language sql stable security definer set search_path=public
as $ select p_id=auth.uid() and exists(select 1 from public.game_profiles p where p.id=p_id and p.role=p_role and p.status=p_status and p.coins=p_coins) $;

create or replace function public.game_group_is_member(p_group uuid,p_user uuid default auth.uid())
returns boolean language sql stable security definer set search_path=public
as $ select exists(select 1 from public.game_group_members m where m.group_id=p_group and m.user_id=p_user) $;

alter table public.game_profiles enable row level security;
drop policy if exists "game profile self update" on public.game_profiles;
create policy "game profile self update" on public.game_profiles
for update to authenticated using (id=auth.uid())
with check (public.game_profile_update_allowed(id,role,status,coins));

alter table public.game_follows enable row level security;
alter table public.game_groups enable row level security;
alter table public.game_group_members enable row level security;
alter table public.game_group_messages enable row level security;
alter table public.game_group_invites enable row level security;
alter table public.game_group_coin_requests enable row level security;
alter table public.game_group_coin_ledger enable row level security;
alter table public.game_group_treasuries enable row level security;
alter table public.game_group_game_invites enable row level security;
alter table public.game_spectators enable row level security;

drop policy if exists "follow list visible" on public.game_follows;
create policy "follow list visible" on public.game_follows for select to authenticated using (public.game_is_active());
drop policy if exists "follow self" on public.game_follows;
create policy "follow self" on public.game_follows for insert to authenticated with check (follower_id=auth.uid() and public.game_is_active());
drop policy if exists "unfollow self" on public.game_follows;
create policy "unfollow self" on public.game_follows for delete to authenticated using (follower_id=auth.uid());

drop policy if exists "groups discoverable" on public.game_groups;
create policy "groups discoverable" on public.game_groups for select to authenticated using (
 public.game_is_active() and (visibility='public' or owner_id=auth.uid() or public.game_is_manager()
 or exists(select 1 from public.game_group_members m where m.group_id=id and m.user_id=auth.uid()))
);
drop policy if exists "group members visible" on public.game_group_members;
create policy "group members visible" on public.game_group_members for select to authenticated using (
 public.game_is_active() and (user_id=auth.uid() or public.game_is_manager() or public.game_group_is_member(group_id,auth.uid()))
);
drop policy if exists "group messages visible" on public.game_group_messages;
create policy "group messages visible" on public.game_group_messages for select to authenticated using (
 public.game_group_is_member(game_group_messages.group_id,auth.uid())
);
drop policy if exists "group invites visible" on public.game_group_invites;
create policy "group invites visible" on public.game_group_invites for select to authenticated using (invited_user_id=auth.uid() or invited_by=auth.uid() or public.game_is_manager());
drop policy if exists "group coin requests visible" on public.game_group_coin_requests;
create policy "group coin requests visible" on public.game_group_coin_requests for select to authenticated using (
 requester_id=auth.uid() or public.game_is_manager() or exists(select 1 from public.game_group_members m where m.group_id=game_group_coin_requests.group_id and m.user_id=auth.uid() and m.member_role in ('owner','moderator'))
);
drop policy if exists "group ledger visible" on public.game_group_coin_ledger;
create policy "group ledger visible" on public.game_group_coin_ledger for select to authenticated using (
 public.game_is_manager() or exists(select 1 from public.game_group_members m where m.group_id=game_group_coin_ledger.group_id and m.user_id=auth.uid())
);
drop policy if exists "group treasury visible" on public.game_group_treasuries;
create policy "group treasury visible" on public.game_group_treasuries for select to authenticated using (
 public.game_is_manager() or exists(select 1 from public.game_group_members m where m.group_id=game_group_treasuries.group_id and m.user_id=auth.uid())
);
drop policy if exists "group game invites visible" on public.game_group_game_invites;
create policy "group game invites visible" on public.game_group_game_invites for select to authenticated using (
 public.game_is_manager() or exists(select 1 from public.game_group_members m where m.group_id=game_group_game_invites.group_id and m.user_id=auth.uid())
);
drop policy if exists "spectators visible" on public.game_spectators;
create policy "spectators visible" on public.game_spectators for select to authenticated using (public.game_is_active());

create or replace function public.game_group_create(p_name text,p_description text default '',p_visibility text default 'public')
returns uuid language plpgsql security definer set search_path=public
as $$
declare gid uuid;
begin
 if not public.game_is_active() then raise exception 'not_authorized'; end if;
 if p_visibility not in ('public','followers') then raise exception 'invalid_visibility'; end if;
 insert into public.game_groups(name,description,owner_id,visibility)
 values(trim(p_name),coalesce(p_description,''),auth.uid(),p_visibility) returning id into gid;
 insert into public.game_group_members(group_id,user_id,member_role) values(gid,auth.uid(),'owner');
 insert into public.game_group_treasuries(group_id) values(gid);
 return gid;
end $$;

create or replace function public.game_group_join(p_group uuid)
returns void language plpgsql security definer set search_path=public
as $$
declare g public.game_groups%rowtype;
begin
 if not public.game_is_active() then raise exception 'not_authorized'; end if;
 select * into g from public.game_groups where id=p_group and is_active for update;
 if not found then raise exception 'group_not_found'; end if;
 if g.visibility='followers' and not exists(select 1 from public.game_follows f where f.follower_id=auth.uid() and f.followed_id=g.owner_id) and not public.game_is_manager() then raise exception 'follow_owner_required'; end if;
 insert into public.game_group_members(group_id,user_id) values(p_group,auth.uid()) on conflict do nothing;
end $$;

create or replace function public.game_group_follow(p_user uuid,p_follow boolean)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not public.game_is_active() or p_user=auth.uid() then raise exception 'not_authorized'; end if;
 if p_follow then insert into public.game_follows(follower_id,followed_id) values(auth.uid(),p_user) on conflict do nothing;
 else delete from public.game_follows where follower_id=auth.uid() and followed_id=p_user; end if;
end $$;

create or replace function public.game_group_send_message(p_group uuid,p_body text)
returns bigint language plpgsql security definer set search_path=public
as $$
declare mid bigint;
begin
 if not public.game_is_active() or not exists(select 1 from public.game_group_members m where m.group_id=p_group and m.user_id=auth.uid()) then raise exception 'not_group_member'; end if;
 if exists(select 1 from public.game_group_members m where m.group_id=p_group and m.user_id=auth.uid() and m.muted_until>now()) then raise exception 'you_are_muted'; end if;
 insert into public.game_group_messages(group_id,sender_id,body) values(p_group,auth.uid(),trim(p_body)) returning id into mid;
 return mid;
end $$;

create or replace function public.game_group_moderate(p_group uuid,p_user uuid,p_action text,p_role text default null)
returns void language plpgsql security definer set search_path=public
as $$
declare actor_role text;
begin
 select member_role into actor_role from public.game_group_members where group_id=p_group and user_id=auth.uid();
 if not public.game_is_manager() and actor_role not in ('owner','moderator') then raise exception 'not_authorized'; end if;
 if p_action='kick' then
   if p_user=(select owner_id from public.game_groups where id=p_group) then raise exception 'cannot_kick_owner'; end if;
   delete from public.game_group_members where group_id=p_group and user_id=p_user;
 elsif p_action='mute' then
   update public.game_group_members set muted_until=now()+interval '1 day' where group_id=p_group and user_id=p_user;
 elsif p_action='unmute' then
   update public.game_group_members set muted_until=null where group_id=p_group and user_id=p_user;
 elsif p_action='promote' and p_role in ('moderator','member') then
   update public.game_group_members set member_role=p_role where group_id=p_group and user_id=p_user and user_id<>(select owner_id from public.game_groups where id=p_group);
 else raise exception 'invalid_action'; end if;
end $$;

create or replace function public.game_group_invite(p_group uuid,p_user uuid)
returns uuid language plpgsql security definer set search_path=public
as $$
declare iid uuid; actor_role text;
begin
 select member_role into actor_role from public.game_group_members where group_id=p_group and user_id=auth.uid();
 if not public.game_is_manager() and actor_role not in ('owner','moderator') then raise exception 'not_authorized'; end if;
 insert into public.game_group_invites(group_id,invited_user_id,invited_by) values(p_group,p_user,auth.uid())
 on conflict(group_id,invited_user_id) do update set status='pending',invited_by=auth.uid(),created_at=now()
 returning id into iid; return iid;
end $$;

create or replace function public.game_group_coin_donate(p_group uuid,p_amount bigint)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not public.game_is_active() or p_amount<1 or p_amount>1000000 then raise exception 'invalid_amount'; end if;
 update public.game_profiles set coins=coins-p_amount where id=auth.uid() and coins>=p_amount;
 if not found then raise exception 'insufficient_coins'; end if;
 update public.game_group_treasuries set balance=balance+p_amount,updated_at=now() where group_id=p_group;
 if not found then raise exception 'group_not_found'; end if;
 insert into public.game_group_coin_ledger(group_id,actor_id,delta,entry_type,note)
 values(p_group,auth.uid(),p_amount,'donation','هدیه به خزانه گروه');
 insert into public.game_coin_ledger(user_id,delta,reason) values(auth.uid(),-p_amount,'group_donation');
end $$;

create or replace function public.game_group_coin_pay(p_group uuid,p_user uuid,p_amount bigint,p_note text default '')
returns void language plpgsql security definer set search_path=public
as $$
declare actor_role text;
begin
 select member_role into actor_role from public.game_group_members where group_id=p_group and user_id=auth.uid();
 if not public.game_is_manager() and actor_role not in ('owner','moderator') then raise exception 'not_authorized'; end if;
 if p_amount<1 then raise exception 'invalid_amount'; end if;
 update public.game_group_treasuries set balance=balance-p_amount,updated_at=now() where group_id=p_group and balance>=p_amount;
 if not found then raise exception 'insufficient_group_coins'; end if;
 update public.game_profiles set coins=coins+p_amount where id=p_user;
 if not found then raise exception 'user_not_found'; end if;
 insert into public.game_group_coin_ledger(group_id,actor_id,recipient_id,delta,entry_type,note)
 values(p_group,auth.uid(),p_user,-p_amount,'payout',coalesce(p_note,'پرداخت از خزانه گروه'));
 insert into public.game_coin_ledger(user_id,delta,reason) values(p_user,p_amount,'group_payout');
end $$;

create or replace function public.game_group_coin_request(p_group uuid,p_amount bigint,p_note text default '')
returns uuid language plpgsql security definer set search_path=public
as $$
declare rid uuid;
begin
 if not exists(select 1 from public.game_group_members where group_id=p_group and user_id=auth.uid()) then raise exception 'not_group_member'; end if;
 if p_amount<1 or p_amount>1000000 then raise exception 'invalid_amount'; end if;
 insert into public.game_group_coin_requests(group_id,requester_id,amount,note)
 values(p_group,auth.uid(),p_amount,coalesce(p_note,'')) returning id into rid;
 return rid;
end $$;

create or replace function public.game_group_coin_review(p_request uuid,p_pay boolean)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_group_coin_requests%rowtype; actor_role text;
begin
 select * into r from public.game_group_coin_requests where id=p_request and status='pending' for update;
 if not found then raise exception 'request_not_found'; end if;
 select member_role into actor_role from public.game_group_members where group_id=r.group_id and user_id=auth.uid();
 if not public.game_is_manager() and actor_role not in ('owner','moderator') then raise exception 'not_authorized'; end if;
 if p_pay then
   update public.game_group_treasuries set balance=balance-r.amount,updated_at=now() where group_id=r.group_id and balance>=r.amount;
   if not found then raise exception 'insufficient_group_coins'; end if;
   update public.game_profiles set coins=coins+r.amount where id=r.requester_id;
   insert into public.game_group_coin_ledger(group_id,actor_id,recipient_id,delta,entry_type,note)
   values(r.group_id,auth.uid(),r.requester_id,-r.amount,'payout','پرداخت درخواست سکه');
   insert into public.game_coin_ledger(user_id,delta,reason) values(r.requester_id,r.amount,'group_coin_request_paid');
   update public.game_group_coin_requests set status='paid',handled_by=auth.uid(),handled_at=now() where id=p_request;
 else
   update public.game_group_coin_requests set status='rejected',handled_by=auth.uid(),handled_at=now() where id=p_request;
 end if;
end $$;

create or replace function public.game_group_invite_respond(p_invite uuid,p_accept boolean)
returns void language plpgsql security definer set search_path=public
as $$
declare i public.game_group_invites%rowtype;
begin
 select * into i from public.game_group_invites where id=p_invite and invited_user_id=auth.uid() and status='pending' for update;
 if not found then raise exception 'invite_not_found'; end if;
 update public.game_group_invites set status=case when p_accept then 'accepted' else 'declined' end where id=p_invite;
 if p_accept then insert into public.game_group_members(group_id,user_id) values(i.group_id,auth.uid()) on conflict do nothing; end if;
end $$;

create or replace function public.game_group_snapshot(p_group uuid)
returns jsonb language plpgsql stable security definer set search_path=public
as $$
declare result jsonb;
begin
 if not exists(select 1 from public.game_group_members where group_id=p_group and user_id=auth.uid()) and not public.game_is_manager() then raise exception 'not_group_member'; end if;
 select jsonb_build_object(
  'group',(select to_jsonb(g) from public.game_groups g where g.id=p_group),
  'members',(select coalesce(jsonb_agg(jsonb_build_object('user_id',m.user_id,'role',m.member_role,'muted_until',m.muted_until,'username',p.username,'display_name',p.display_name,'avatar_url',p.avatar_url) order by m.joined_at),'[]'::jsonb) from public.game_group_members m join public.game_profiles p on p.id=m.user_id where m.group_id=p_group),
  'messages',(select coalesce(jsonb_agg(to_jsonb(x) order by x.created_at desc),'[]'::jsonb) from (select * from public.game_group_messages where group_id=p_group order by created_at desc limit 100) x),
  'treasury',(select balance from public.game_group_treasuries where group_id=p_group),
  'ledger',(select coalesce(jsonb_agg(jsonb_build_object('id',l.id,'actor',a.username,'recipient',p.username,'delta',l.delta,'type',l.entry_type,'note',l.note,'created_at',l.created_at) order by l.created_at desc),'[]'::jsonb) from (select * from public.game_group_coin_ledger where group_id=p_group order by created_at desc limit 100) l join public.game_profiles a on a.id=l.actor_id left join public.game_profiles p on p.id=l.recipient_id),
  'requests',(select coalesce(jsonb_agg(to_jsonb(q) order by q.created_at desc),'[]'::jsonb) from public.game_group_coin_requests q where q.group_id=p_group and q.status='pending')
 ) into result;
 return result;
end $$;

grant execute on function public.game_group_create(text,text,text) to authenticated;
grant execute on function public.game_group_join(uuid) to authenticated;
grant execute on function public.game_group_follow(uuid,boolean) to authenticated;
grant execute on function public.game_group_send_message(uuid,text) to authenticated;
grant execute on function public.game_group_moderate(uuid,uuid,text,text) to authenticated;
grant execute on function public.game_group_invite(uuid,uuid) to authenticated;
grant execute on function public.game_group_coin_donate(uuid,bigint) to authenticated;
grant execute on function public.game_group_coin_pay(uuid,uuid,bigint,text) to authenticated;
grant execute on function public.game_group_coin_request(uuid,bigint,text) to authenticated;
grant execute on function public.game_group_coin_review(uuid,boolean) to authenticated;
grant execute on function public.game_group_invite_respond(uuid,boolean) to authenticated;
grant execute on function public.game_group_snapshot(uuid) to authenticated;

commit;
