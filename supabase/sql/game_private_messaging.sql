-- مرکز ارتباطی بازی: پیام خصوصی بازیکن‌ها و گفتگوی امن با مدیر اصلی
create table if not exists public.game_private_messages (
  id bigint generated always as identity primary key,
  sender_id uuid not null references public.game_profiles(id) on delete cascade,
  recipient_id uuid not null references public.game_profiles(id) on delete cascade,
  channel text not null check (channel in ('player','admin')),
  body text not null check (char_length(body) between 1 and 500),
  created_at timestamptz not null default now(),
  read_at timestamptz,
  check (sender_id <> recipient_id)
);
create index if not exists game_private_messages_pair_idx
  on public.game_private_messages(channel, sender_id, recipient_id, id desc);
create index if not exists game_private_messages_recipient_idx
  on public.game_private_messages(recipient_id, read_at, id desc);
alter table public.game_private_messages enable row level security;
revoke all on public.game_private_messages from anon, authenticated;

create or replace function public.game_private_players()
returns jsonb language plpgsql stable security definer set search_path=public
as $$
declare outv jsonb;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select coalesce(jsonb_agg(jsonb_build_object('username',username,'role',role)
   order by case when role='owner' then 0 else 1 end, username),'[]'::jsonb)
 into outv from public.game_profiles
 where status='active' and id<>auth.uid() and role in ('player','owner');
 return outv;
end $$;

create or replace function public.game_private_send(p_to_username text,p_body text,p_channel text default 'player')
returns bigint language plpgsql security definer set search_path=public
as $$
declare target uuid; mid bigint; myrole text; targetrole text; clean text:=trim(coalesce(p_body,''));
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if char_length(clean) not between 1 and 500 then raise exception 'invalid_message'; end if;
 if p_channel not in ('player','admin') then raise exception 'invalid_channel'; end if;
 select role into myrole from public.game_profiles where id=auth.uid() and status='active';
 select id,role into target,targetrole from public.game_profiles
 where username=lower(trim(coalesce(p_to_username,''))) and status='active';
 if target is null or target=auth.uid() then raise exception 'recipient_not_found'; end if;
 if p_channel='admin' and targetrole<>'owner' then raise exception 'owner_only'; end if;
 if p_channel='player' and (myrole in ('owner','manager') or targetrole in ('owner','manager')) then
   raise exception 'invalid_player_chat';
 end if;
 insert into public.game_private_messages(sender_id,recipient_id,channel,body)
 values(auth.uid(),target,p_channel,clean) returning id into mid;
 return mid;
end $$;

create or replace function public.game_private_snapshot(p_other_username text,p_channel text default 'player')
returns jsonb language plpgsql security definer set search_path=public
as $$
declare other_id uuid; myrole text; result jsonb;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select role into myrole from public.game_profiles where id=auth.uid();
 if p_channel not in ('player','admin') then raise exception 'invalid_channel'; end if;
 select id into other_id from public.game_profiles
 where username=lower(trim(coalesce(p_other_username,''))) and status='active';
 if other_id is null or other_id=auth.uid() then raise exception 'recipient_not_found'; end if;
 if p_channel='admin' then
   if myrole in ('owner','manager') then
     if not exists(select 1 from public.game_profiles where id=other_id and role='player') then raise exception 'invalid_admin_thread'; end if;
   else
     if not exists(select 1 from public.game_profiles where id=other_id and role='owner') then raise exception 'owner_only'; end if;
   end if;
 elsif myrole in ('owner','manager') or not exists(select 1 from public.game_profiles where id=other_id and role='player') then
   raise exception 'invalid_player_chat';
 end if;
 update public.game_private_messages set read_at=now()
 where channel=p_channel and recipient_id=auth.uid() and sender_id=other_id and read_at is null;
 select coalesce(jsonb_agg(jsonb_build_object(
   'id',m.id,'body',m.body,'created_at',m.created_at,'sender',sp.username,
   'mine',m.sender_id=auth.uid()
 ) order by m.id),'[]'::jsonb)
 into result from (
   select * from public.game_private_messages
   where channel=p_channel and
    ((sender_id=auth.uid() and recipient_id=other_id) or
     (sender_id=other_id and recipient_id=auth.uid()))
   order by id desc limit 100
 ) m join public.game_profiles sp on sp.id=m.sender_id;
 return jsonb_build_object('messages',result);
end $$;

create or replace function public.game_private_unread_count()
returns integer language sql stable security definer set search_path=public
as $$
 select count(*)::integer from public.game_private_messages
 where recipient_id=auth.uid() and read_at is null
$$;

create or replace function public.game_private_admin_inbox()
returns jsonb language plpgsql stable security definer set search_path=public
as $$
declare r jsonb;
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 select coalesce(jsonb_agg(jsonb_build_object(
  'username',p.username,'unread',coalesce(x.n,0),'last_message',x.last_body,'last_at',x.last_at
 ) order by x.last_at desc),'[]'::jsonb)
 into r
 from public.game_profiles p
 join lateral (
   select count(*) filter(where recipient_id=auth.uid() and read_at is null)::integer n,
          (array_agg(body order by id desc))[1] last_body,
          max(created_at) last_at
   from public.game_private_messages m
   where m.channel='admin' and
    ((m.sender_id=p.id and m.recipient_id=auth.uid()) or
     (m.sender_id=auth.uid() and m.recipient_id=p.id))
 ) x on x.last_at is not null
 where p.role='player' and p.status='active';
 return r;
end $$;

grant execute on function public.game_private_players() to authenticated;
grant execute on function public.game_private_send(text,text,text) to authenticated;
grant execute on function public.game_private_snapshot(text,text) to authenticated;
grant execute on function public.game_private_unread_count() to authenticated;
grant execute on function public.game_private_admin_inbox() to authenticated;
