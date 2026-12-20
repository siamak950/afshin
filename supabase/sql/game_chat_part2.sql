-- بخش ۲ از ۲: انتقال سکه، پاسخ درخواست و مدیریت پیام
-- فقط بعد از اجرای موفق بخش ۱ این بخش را اجرا کن.

create or replace function public.game_chat_transfer_coin(p_game_key text,p_to_username text,p_amount bigint)
returns void language plpgsql security definer set search_path=public
as $$
declare target uuid; from_name text; to_name text;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_game_key !~ '^[a-z0-9_]{2,40}$' or p_amount not between 1 and 100000 then raise exception 'invalid_transfer'; end if;
 select id,username into target,to_name from public.game_profiles
 where username=lower(trim(p_to_username)) and status='active' for update;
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
 select * into r from public.game_chat_coin_requests
 where id=p_request and recipient_id=auth.uid() and status='pending' for update;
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
 update public.game_chat_coin_requests
 set status=case when p_accept then 'accepted' else 'rejected' end,responded_at=now()
 where id=r.id;
 select username into from_name from public.game_profiles where id=r.requester_id;
 select username into to_name from public.game_profiles where id=auth.uid();
 insert into public.game_lobby_chat_messages(game_key,sender_id,body,message_type)
 values(r.game_key,auth.uid(),
 case when p_accept then '✅ @'||to_name||' درخواست '||r.amount||' سکه از @'||from_name||' را پذیرفت.'
 else '❌ @'||to_name||' درخواست سکه @'||from_name||' را رد کرد.' end,'system');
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

do $$
begin
 alter publication supabase_realtime add table public.game_lobby_chat_messages;
exception when duplicate_object then null;
when undefined_object then null;
end $$;
