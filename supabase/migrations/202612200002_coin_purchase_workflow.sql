-- Coin purchase workflow: manager-controlled pricing, bank details, receipt review and atomic crediting.
create table if not exists public.game_coin_shop_settings (
  id boolean primary key default true check (id),
  price_per_100 bigint not null default 10000 check (price_per_100 > 0),
  card_number text not null default '',
  card_holder text not null default '',
  updated_at timestamptz not null default now()
);
insert into public.game_coin_shop_settings(id) values(true) on conflict(id) do nothing;
alter table public.game_coin_requests add column if not exists price_toman bigint not null default 0;
alter table public.game_coin_requests add column if not exists receipt_path text not null default '';
create index if not exists game_coin_requests_status_created_idx on public.game_coin_requests(status,created_at desc);
alter table public.game_coin_shop_settings enable row level security;
drop policy if exists "active users read coin shop settings" on public.game_coin_shop_settings;
create policy "active users read coin shop settings" on public.game_coin_shop_settings for select to authenticated using (public.game_is_active());
revoke all on public.game_coin_shop_settings from anon, authenticated;
grant select on public.game_coin_shop_settings to authenticated;

insert into storage.buckets(id,name,public,file_size_limit,allowed_mime_types)
values('game-receipts','game-receipts',false,5242880,array['image/jpeg','image/png','image/webp'])
on conflict(id) do update set public=false,file_size_limit=5242880,allowed_mime_types=array['image/jpeg','image/png','image/webp'];
drop policy if exists "players upload own coin receipts" on storage.objects;
create policy "players upload own coin receipts" on storage.objects for insert to authenticated
with check (bucket_id='game-receipts' and (storage.foldername(name))[1]=auth.uid()::text and public.game_is_active());
drop policy if exists "players read own coin receipts and managers read all" on storage.objects;
create policy "players read own coin receipts and managers read all" on storage.objects for select to authenticated
using (bucket_id='game-receipts' and ((storage.foldername(name))[1]=auth.uid()::text or public.game_is_manager()));

create or replace function public.game_coin_shop_config()
returns jsonb language plpgsql stable security definer set search_path=public
as $$
declare s public.game_coin_shop_settings%rowtype;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 select * into s from public.game_coin_shop_settings where id=true;
 return jsonb_build_object('price_per_100',s.price_per_100,'card_number',s.card_number,'card_holder',s.card_holder);
end $$;

create or replace function public.game_coin_shop_update(p_price_per_100 bigint,p_card_number text,p_card_holder text)
returns void language plpgsql security definer set search_path=public
as $$
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 if p_price_per_100<1 or p_price_per_100>1000000000 then raise exception 'invalid_price'; end if;
 if length(coalesce(p_card_number,''))>32 or (coalesce(p_card_number,'')<>'' and p_card_number !~ '^[0-9]{16,32}$') then raise exception 'invalid_card_number'; end if;
 if length(coalesce(p_card_holder,''))>100 then raise exception 'invalid_card_holder'; end if;
 update public.game_coin_shop_settings set price_per_100=p_price_per_100,card_number=coalesce(p_card_number,''),card_holder=coalesce(p_card_holder,''),updated_at=now() where id=true;
end $$;

create or replace function public.game_coin_request_purchase(p_amount bigint,p_receipt_path text)
returns uuid language plpgsql security definer set search_path=public
as $$
declare s public.game_coin_shop_settings%rowtype; request_id uuid; total bigint;
begin
 if not public.game_is_active() then raise exception 'not_active'; end if;
 if p_amount<1 or p_amount>100000 then raise exception 'invalid_coin_amount'; end if;
 if coalesce(p_receipt_path,'') !~ ('^'||auth.uid()::text||'/[A-Za-z0-9_-]+\.(jpg|png|webp)$') then raise exception 'invalid_receipt_path'; end if;
 select * into s from public.game_coin_shop_settings where id=true;
 if s.card_number='' then raise exception 'payment_not_configured'; end if;
 total:=ceil(p_amount::numeric*s.price_per_100/100)::bigint;
 insert into public.game_coin_requests(user_id,amount,note,status,price_toman,receipt_path)
 values(auth.uid(),p_amount,'coin purchase with receipt','pending',total,p_receipt_path)
 returning id into request_id;
 return request_id;
end $$;

create or replace function public.game_manager_review_coin_request(p_request uuid,p_approve boolean)
returns void language plpgsql security definer set search_path=public
as $$
declare r public.game_coin_requests%rowtype;
begin
 if not public.game_is_manager() then raise exception 'not_authorized'; end if;
 select * into r from public.game_coin_requests where id=p_request and status='pending' for update;
 if not found then raise exception 'pending_request_not_found_or_already_reviewed'; end if;
 update public.game_coin_requests set status=case when p_approve then 'approved' else 'rejected' end,reviewed_by=auth.uid(),reviewed_at=now() where id=p_request;
 if p_approve then
   update public.game_profiles set coins=coins+r.amount,updated_at=now() where id=r.user_id;
   if not found then raise exception 'player_not_found'; end if;
   insert into public.game_coin_ledger(user_id,delta,reason,reference_id) values(r.user_id,r.amount,'coin_purchase_approved',r.id);
 end if;
end $$;

grant execute on function public.game_coin_shop_config() to authenticated;
grant execute on function public.game_coin_shop_update(bigint,text,text) to authenticated;
grant execute on function public.game_coin_request_purchase(bigint,text) to authenticated;
grant execute on function public.game_manager_review_coin_request(uuid,boolean) to authenticated;
