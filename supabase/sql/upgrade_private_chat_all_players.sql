-- توسعه چت خصوصی: نمایش همه کاربران، گفتگوی دوطرفه با مدیر اصلی و چت بین بازیکن‌ها/مدیرها
-- این فایل را یک‌بار در Supabase SQL Editor اجرا کنید.

create or replace function public.game_private_players()
returns jsonb language plpgsql stable security definer set search_path=public
as $$
declare outv jsonb;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select coalesce(jsonb_agg(jsonb_build_object('username',p.username,'role',p.role)
   order by case when p.role='owner' then 0 when p.role='manager' then 1 else 2 end, p.username),'[]'::jsonb)
 into outv
 from public.game_profiles p
 where p.status='active' and p.id<>auth.uid()
   and p.role in ('player','owner','manager');
 return outv;
end $$;

create or replace function public.game_private_send(p_to_username text,p_body text,p_channel text default 'player')
returns bigint language plpgsql security definer set search_path=public
as $$
declare
 target uuid;
 myrole text;
 targetrole text;
 mid bigint;
 clean text:=trim(coalesce(p_body,''));
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if char_length(clean) not between 1 and 500 then raise exception 'invalid_message'; end if;
 if p_channel not in ('player','admin') then raise exception 'invalid_channel'; end if;

 select role into myrole from public.game_profiles
 where id=auth.uid() and status='active';
 if myrole is null then raise exception 'not_active'; end if;

 select id,role into target,targetrole from public.game_profiles
 where username=lower(trim(coalesce(p_to_username,''))) and status='active'
   and role in ('player','owner','manager');
 if target is null or target=auth.uid() then raise exception 'recipient_not_found'; end if;

 if p_channel='admin' then
   if not ((myrole='owner' and targetrole in ('player','manager'))
        or (targetrole='owner' and myrole in ('player','manager'))) then
     raise exception 'invalid_admin_thread';
   end if;
 else
   if myrole='owner' or targetrole='owner' then
     raise exception 'use_admin_channel';
   end if;
 end if;

 insert into public.game_private_messages(sender_id,recipient_id,channel,body)
 values(auth.uid(),target,p_channel,clean) returning id into mid;
 return mid;
end $$;

create or replace function public.game_private_snapshot(p_other_username text,p_channel text default 'player')
returns jsonb language plpgsql security definer set search_path=public
as $$
declare
 other_id uuid;
 myrole text;
 otherrole text;
 result jsonb;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_channel not in ('player','admin') then raise exception 'invalid_channel'; end if;

 select role into myrole from public.game_profiles
 where id=auth.uid() and status='active';
 if myrole is null then raise exception 'not_active'; end if;

 select id,role into other_id,otherrole from public.game_profiles
 where username=lower(trim(coalesce(p_other_username,''))) and status='active'
   and role in ('player','owner','manager');
 if other_id is null or other_id=auth.uid() then raise exception 'recipient_not_found'; end if;

 if p_channel='admin' then
   if not ((myrole='owner' and otherrole in ('player','manager'))
        or (otherrole='owner' and myrole in ('player','manager'))) then
     raise exception 'invalid_admin_thread';
   end if;
 else
   if myrole='owner' or otherrole='owner' then
     raise exception 'use_admin_channel';
   end if;
 end if;

 update public.game_private_messages
 set read_at=now()
 where channel=p_channel and recipient_id=auth.uid()
   and sender_id=other_id and read_at is null;

 select coalesce(jsonb_agg(jsonb_build_object(
   'id',m.id,'body',m.body,'created_at',m.created_at,'sender',sp.username,
   'mine',m.sender_id=auth.uid()
 ) order by m.id),'[]'::jsonb)
 into result
 from (
   select * from public.game_private_messages
   where channel=p_channel and
    ((sender_id=auth.uid() and recipient_id=other_id)
      or (sender_id=other_id and recipient_id=auth.uid()))
   order by id desc limit 100
 ) m
 join public.game_profiles sp on sp.id=m.sender_id;

 return jsonb_build_object('messages',result);
end $$;

grant execute on function public.game_private_players() to authenticated;
grant execute on function public.game_private_send(text,text,text) to authenticated;
grant execute on function public.game_private_snapshot(text,text) to authenticated;
