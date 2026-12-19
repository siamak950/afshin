-- Run once in Supabase SQL Editor.
-- Atomic wallet debit + order creation + inventory assignment + subscription activation.
create or replace function public.purchase_product_with_wallet(
  p_telegram_id text,
  p_product_id bigint,
  p_quantity integer
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_product public.products%rowtype;
  v_balance bigint;
  v_required bigint;
  v_base_price bigint;
  v_volume integer;
  v_is_config boolean;
  v_is_proxy boolean;
  v_inventory public.inventory%rowtype;
  v_order public.orders%rowtype;
  v_expiry timestamptz;
  v_orders jsonb := '[]'::jsonb;
  v_config text;
  v_n integer;
  v_total bigint;
  v_stock_count integer;
begin
  if p_quantity is null or p_quantity < 1 or p_quantity > 20 then
    return jsonb_build_object('ok',false,'error','invalid_quantity');
  end if;

  select * into v_product
  from products
  where id=p_product_id and active=true;

  if not found then
    return jsonb_build_object('ok',false,'error','product_unavailable');
  end if;

  v_volume := coalesce(round(v_product.volume_gb)::integer,0);
  v_is_config := v_volume in (10,20,50,100)
    and lower(coalesce(v_product.service_type,'')) ~ '(vpn|config|کانفیگ|vless|vmess)';
  v_base_price := case when v_is_config then
    case v_volume when 10 then 100 when 20 then 200 when 50 then 300 when 100 then 800 end
    else v_product.price end;
  v_total := v_base_price + ((p_quantity-1)*10);
  v_is_proxy := lower(coalesce(v_product.service_type,'') || ' ' || coalesce(v_product.name,'')) ~ '(mt.?proto|socks.?5)';

  -- Lock the wallet row so simultaneous purchases cannot overspend.
  select balance into v_balance from wallets
  where telegram_id=p_telegram_id for update;

  if not found then
    v_balance := 0;
  end if;
  if v_balance < v_total then
    return jsonb_build_object('ok',false,'error','insufficient_balance',
      'balance',v_balance,'required',v_total);
  end if;

  -- Verify enough inventory exists before making any reservation.
  if not v_is_proxy then
    select count(*) into v_stock_count from inventory
    where product_id=p_product_id and status='available';
    if v_stock_count < p_quantity then
      return jsonb_build_object('ok',false,'error','out_of_stock');
    end if;
    for v_n in 1..p_quantity loop
      select * into v_inventory
      from inventory
      where product_id=p_product_id and status='available'
      order by id
      limit 1
      for update skip locked;
      if not found then
        raise exception 'Inventory changed during purchase; retry';
      end if;
      update inventory set status='assigned', assigned_to=p_telegram_id
      where id=v_inventory.id;
      v_config := v_inventory.config_text;

      insert into orders(telegram_id,product_id,product_name,price,status)
      values(p_telegram_id,p_product_id,
        v_product.name || case when p_quantity>1 then ' (کاربر '||v_n||' از '||p_quantity||')' else '' end,
        case when v_n=1 then v_base_price else 10 end,'approved')
      returning * into v_order;

      v_expiry := case when v_product.duration_days is not null
        then now() + make_interval(days => v_product.duration_days) else null end;
      insert into subscriptions(telegram_id,order_id,service_type,total_gb,used_gb,starts_at,expires_at,status,config_text)
      values(p_telegram_id,v_order.id,v_product.service_type,v_product.volume_gb,0,now(),v_expiry,'active',v_config);

      v_orders := v_orders || jsonb_build_array(jsonb_build_object(
        'order_id',v_order.id,'product_name',v_order.product_name,'price',v_order.price,'config_text',v_config));
    end loop;
  else
    for v_n in 1..p_quantity loop
      insert into orders(telegram_id,product_id,product_name,price,status)
      values(p_telegram_id,p_product_id,
        v_product.name || case when p_quantity>1 then ' (کاربر '||v_n||' از '||p_quantity||')' else '' end,
        case when v_n=1 then v_base_price else 10 end,'approved')
      returning * into v_order;
      v_orders := v_orders || jsonb_build_array(jsonb_build_object(
        'order_id',v_order.id,'product_name',v_order.product_name,'price',v_order.price,'config_text',null));
    end loop;
  end if;

  update wallets set balance=balance-v_total, updated_at=now()
  where telegram_id=p_telegram_id;
  if not found then
    insert into wallets(telegram_id,balance) values(p_telegram_id,0);
  end if;

  insert into wallet_transactions(telegram_id,amount,kind,description,reference_id)
  values(p_telegram_id,-v_total,'purchase','خرید خودکار از فروشگاه',null);

  return jsonb_build_object('ok',true,'charged',v_total,'balance',v_balance-v_total,
    'product_name',v_product.name,'orders',v_orders);
end;
$$;

revoke all on function public.purchase_product_with_wallet(text,bigint,integer) from public, anon, authenticated;
grant execute on function public.purchase_product_with_wallet(text,bigint,integer) to service_role;
