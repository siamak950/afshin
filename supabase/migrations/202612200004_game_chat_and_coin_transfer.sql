-- Per-game live chat and secure player-to-player virtual coin transfers.
-- Apply after 202612200003_telegram_identity.sql. Virtual points only.
create table if not exists public.game_lobby_chat_messages (
  id bigint generated always as identity primary key,
  game_key text not null check (game_key ~ '^[a-z0-9_]{2,40}$'),
  sender_id uuid not null references public.game_profiles(id) on delete cascade,
  body text not null check (char_length(body) between 1 and 500),
  message_type text not null default 'text' check (message_type in ('text','system')),
  created_at timestamptz not null default now()
);
create index if not exists game_lobby_chat_messages_game_id_idx
  on public.game_lobby_chat_messages(game_key,id desc);

create table if not exists public.game_chat_coin_requests (
  id uuid primary key default gen_random_uuid(),
  game_key text not null check (game_key ~ '^[a-z0-9_]{2,40}$'),
  requester_id uuid not null references public.game_profiles(id) on delete cascade,
  recipient_id uuid not null references public.game_profiles(id) on delete cascade,
  amount bigint not null check (amount between 1 and 100000),
  status text not null default 'pending' check (status in ('pending','accepted','rejected')),
  created_at timestamptz not null default now(),
  responded_at timestamptz,
  check (requester_id <> recipient_id)
);
create index if not exists game_chat_coin_requests_recipient_idx
  on public.game_chat_coin_requests(recipient_id,status,created_at desc);

alter table public.game_lobby_chat_messages enable row level security;
alter table public.game_chat_coin_requests enable row level security;
drop policy if exists "active users read game lobby chat" on public.game_lobby_chat_messages;
create policy "active users read game lobby chat"
on public.game_lobby_chat_messages for select to authenticated
using (public.game_is_active());
drop policy if exists "participants read own chat coin requests" on public.game_chat_coin_requests;
create policy "participants read own chat coin requests"
on public.game_chat_coin_requests for select to authenticated
using (requester_id=auth.uid() or recipient_id=auth.uid() or public.game_is_manager());

revoke insert, update, delete on public.game_lobby_chat_messages from anon, authenticated;
revoke insert, update, delete on public.game_chat_coin_requests from anon, authenticated;

create or replace function public.game_chat_snapshot(p_game_key text)
returns jsonb language plpgsql stable security definer set search_path=public
as $$
declare result jsonb;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_game_key !~ '^[a-z0-9_]{2,40}$' then raise exception 'invalid_game_key'; end if;
 select jsonb_build_object(
   'messages',coalesce((
     select jsonb_agg(x order by x.id)
     from (
       select m.id,m.body,m.message_type,m.created_at,p.username,p.role
       from public.game_lobby_chat_messages m
       join public.game_profiles p on p.id=m.sender_id
       where m.game_key=p_game_key
       order by m.id desc limit 60
     ) x
   ),'[]'::jsonb),
   'requests',coalesce((
     select jsonb_agg(jsonb_build_object(
       'id',r.id,'amount',r.amount,'created_at',r.created_at,
       'requester',a.username,'recipient',b.username
     ) order by r.created_at desc)
     from public.game_chat_coin_requests r
     join public.game_profiles a on a.id=r.requester_id
     join public.game_profiles b on b.id=r.recipient_id
     where r.recipient_id=auth.uid() and r.status='pending'
   ),'[]'::jsonb)
 ) into result;
 return result;
end $$;

create or replace function public.game_chat_send_message(p_game_key text,p_body text)
returns bigint language plpgsql security definer set search_path=public
as $$
declare mid bigint; clean text:=trim(coalesce(p_body,''));
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_game_key !~ '^[a-z0-9_]{2,40}$' or char_length(clean) not between 1 and 500 then raise exception 'invalid_message'; end if;
 insert into public.game_lobby_chat_messages(game_key,sender_id,body)
 values(p_game_key,auth.uid(),clean) returning id into mid;
 return mid;
end $$;

create or replace function public.game_chat_request_coin(p_game_key text,p_to_username text,p_amount bigint)
returns uuid language plpgsql security definer set search_path=public
as $$
declare target uuid; rid uuid; from_name text; clean_name text:=lower(trim(coalesce(p_to_username,'')));
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_game_key !~ '^[a-z0-9_]{2,40} select id into target from public.game_profiles where username=clean_name and status='active';
 if target is null then raise exception 'recipient_not_found'; end if;
 if target=auth.uid() then raise exception 'cannot_request_self'; end if;
 select username into from_name from public.game_profiles where id=auth.uid();
 insert into public.game_chat_coin_requests(game_key,requester_id,recipient_id,amount)
 values(p_game_key,auth.uid(),target,p_amount) returning id into rid;
 insert into public.game_lobby_chat_messages(game_key,sender_id,body,message_type)
 values(p_game_key,auth.uid(),'🪙 @'||from_name||' از @'||clean_name||' درخواست '||p_amount||' سکه کرد.','system');
 return rid;
end $$;

create or replace function public.game_chat_transfer_coin(p_game_key text,p_to_username text,p_amount bigint)
returns void language plpgsql security definer set search_path=public
as $$
declare target uuid; from_name text; to_name text;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_game_key !~ '^[a-z0-9_]{2,40}$' or p_amount not between 1 and 100000 then raise exception 'invalid_transfer'; end if;
 select id,username into target,to_name from public.game_profiles where username=lower(trim(p_to_username)) and status='active' for update;
 if target is null then raise exception 'recipient_not_found'; end if;
 if target=auth.uid() then raise exception 'cannot_transfer_self'; end if;
 select username into from_name from public.game_profiles where id=auth.uid();
 perform 1 from public.game_profiles where id=auth.uid() for update;
 update public.game_profiles set coins=coins-p_amount,updated_at=now()
 where id=auth.uid() and coins>=p_amount;
 if not found then raise exception 'insufficient_coins'; end if;
 update public.game_profiles set coins=coins+p_amount,updated_at=now() where id=target;
 insert into public.game_coin_ledger(user_id,delta,reason) values
 (auth.uid(),-p_amount,'player_chat_transfer_out'),
 (target,p_amount,'player_chat_transfer_in');
 insert into public.game_lobby_chat_messages(game_key,sender_id,body,message_type)
 values(p_game_key,auth.uid(),'🎁 @'||from_name||' برای @'||to_name||' تعداد '||p_amount||' سکه فرستاد.','system');
end $$;

create or replace function public.game_chat_respond_coin_request(p_request uuid,p_accept boolean)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_chat_coin_requests%rowtype; from_name text; to_name text;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select * into r from public.game_chat_coin_requests where id=p_request and recipient_id=auth.uid() and status='pending' for update;
 if not found then raise exception 'request_not_found'; end if;
 if p_accept then
   perform 1 from public.game_profiles where id=auth.uid() for update;
   update public.game_profiles set coins=coins-r.amount,updated_at=now()
   where id=auth.uid() and coins>=r.amount;
   if not found then raise exception 'insufficient_coins'; end if;
   update public.game_profiles set coins=coins+r.amount,updated_at=now() where id=r.requester_id;
   insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values
   (auth.uid(),-r.amount,'player_chat_request_out',r.id),
   (r.requester_id,r.amount,'player_chat_request_in',r.id);
 end if;
 update public.game_chat_coin_requests set status=case when p_accept then 'accepted' else 'rejected' end,responded_at=now() where id=r.id;
 select username into from_name from public.game_profiles where id=r.requester_id;
 select username into to_name from public.game_profiles where id=auth.uid();
 insert into public.game_lobby_chat_messages(game_key,sender_id,body,message_type)
 values(r.game_key,auth.uid(),case when p_accept then '✅ @'||to_name||' درخواست '||r.amount||' سکه از @'||from_name||' را پذیرفت.' else '❌ @'||to_name||' درخواست سکه @'||from_name||' را رد کرد.' end,'system');
end $$;

create or replace function public.game_chat_delete_message(p_message bigint)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 delete from public.game_lobby_chat_messages where id=p_message;
 if not found then raise exception 'message_not_found'; end if;
end $$;

grant execute on function public.game_chat_snapshot(text) to authenticated;
grant execute on function public.game_chat_send_message(text,text) to authenticated;
grant execute on function public.game_chat_request_coin(text,text,bigint) to authenticated;
grant execute on function public.game_chat_transfer_coin(text,text,bigint) to authenticated;
grant execute on function public.game_chat_respond_coin_request(uuid,boolean) to authenticated;
grant execute on function public.game_chat_delete_message(bigint) to authenticated;

do $$ begin
 alter publication supabase_realtime add table public.game_lobby_chat_messages;
exception when duplicate_object then null; when undefined_object then null; end $$;
 or p_amount not between 1 and 100000 then raise exception 'invalid_request'; end if;
 select id into target from public.game_profiles where username=clean_name and status='active';
 if target is null then raise exception 'recipient_not_found'; end if;
 if target=auth.uid() then raise exception 'cannot_request_self'; end if;
 select username into from_name from public.game_profiles where id=auth.uid();
 insert into public.game_chat_coin_requests(game_key,requester_id,recipient_id,amount)
 values(p_game_key,auth.uid(),target,p_amount) returning id into rid;
 insert into public.game_lobby_chat_messages(game_key,sender_id,body,message_type)
 values(p_game_key,auth.uid(),'🪙 @'||from_name||' از @'||clean_name||' درخواست '||p_amount||' سکه کرد.','system');
 return rid;
end $$;

create or replace function public.game_chat_transfer_coin(p_game_key text,p_to_username text,p_amount bigint)
returns void language plpgsql security definer set search_path=public
as $$
declare target uuid; from_name text; to_name text;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_game_key !~ '^[a-z0-9_]{2,40}$' or p_amount not between 1 and 100000 then raise exception 'invalid_transfer'; end if;
 select id,username into target,to_name from public.game_profiles where username=lower(trim(p_to_username)) and status='active' for update;
 if target is null then raise exception 'recipient_not_found'; end if;
 if target=auth.uid() then raise exception 'cannot_transfer_self'; end if;
 select username into from_name from public.game_profiles where id=auth.uid();
 perform 1 from public.game_profiles where id=auth.uid() for update;
 update public.game_profiles set coins=coins-p_amount,updated_at=now()
 where id=auth.uid() and coins>=p_amount;
 if not found then raise exception 'insufficient_coins'; end if;
 update public.game_profiles set coins=coins+p_amount,updated_at=now() where id=target;
 insert into public.game_coin_ledger(user_id,delta,reason) values
 (auth.uid(),-p_amount,'player_chat_transfer_out'),
 (target,p_amount,'player_chat_transfer_in');
 insert into public.game_lobby_chat_messages(game_key,sender_id,body,message_type)
 values(p_game_key,auth.uid(),'🎁 @'||from_name||' برای @'||to_name||' تعداد '||p_amount||' سکه فرستاد.','system');
end $$;

create or replace function public.game_chat_respond_coin_request(p_request uuid,p_accept boolean)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_chat_coin_requests%rowtype; from_name text; to_name text;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select * into r from public.game_chat_coin_requests where id=p_request and recipient_id=auth.uid() and status='pending' for update;
 if not found then raise exception 'request_not_found'; end if;
 if p_accept then
   perform 1 from public.game_profiles where id=auth.uid() for update;
   update public.game_profiles set coins=coins-r.amount,updated_at=now()
   where id=auth.uid() and coins>=r.amount;
   if not found then raise exception 'insufficient_coins'; end if;
   update public.game_profiles set coins=coins+r.amount,updated_at=now() where id=r.requester_id;
   insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values
   (auth.uid(),-r.amount,'player_chat_request_out',r.id),
   (r.requester_id,r.amount,'player_chat_request_in',r.id);
 end if;
 update public.game_chat_coin_requests set status=case when p_accept then 'accepted' else 'rejected' end,responded_at=now() where id=r.id;
 select username into from_name from public.game_profiles where id=r.requester_id;
 select username into to_name from public.game_profiles where id=auth.uid();
 insert into public.game_lobby_chat_messages(game_key,sender_id,body,message_type)
 values(r.game_key,auth.uid(),case when p_accept then '✅ @'||to_name||' درخواست '||r.amount||' سکه از @'||from_name||' را پذیرفت.' else '❌ @'||to_name||' درخواست سکه @'||from_name||' را رد کرد.' end,'system');
end $$;

create or replace function public.game_chat_delete_message(p_message bigint)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 delete from public.game_lobby_chat_messages where id=p_message;
 if not found then raise exception 'message_not_found'; end if;
end $$;

grant execute on function public.game_chat_snapshot(text) to authenticated;
grant execute on function public.game_chat_send_message(text,text) to authenticated;
grant execute on function public.game_chat_request_coin(text,text,bigint) to authenticated;
grant execute on function public.game_chat_transfer_coin(text,text,bigint) to authenticated;
grant execute on function public.game_chat_respond_coin_request(uuid,boolean) to authenticated;
grant execute on function public.game_chat_delete_message(bigint) to authenticated;

do $$ begin
 alter publication supabase_realtime add table public.game_lobby_chat_messages;
exception when duplicate_object then null; when undefined_object then null; end $$;
