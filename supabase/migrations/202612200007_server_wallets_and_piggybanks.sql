-- Server-owned wallets and piggybanks. Apply after migrations 001-006.
-- All balances and game outcomes are changed only inside SECURITY DEFINER RPCs.

create table if not exists public.game_piggybanks (
  bank_type text primary key check (bank_type in ('donation','loss')),
  balance bigint not null default 0 check (balance >= 0),
  updated_at timestamptz not null default now()
);

insert into public.game_piggybanks(bank_type,balance)
values ('donation',0),('loss',0)
on conflict (bank_type) do nothing;

create table if not exists public.game_piggybank_ledger (
  id bigint generated always as identity primary key,
  bank_type text not null check (bank_type in ('donation','loss')),
  delta bigint not null check (delta <> 0),
  player_id uuid references public.game_profiles(id) on delete set null,
  actor_id uuid references public.game_profiles(id) on delete set null,
  reason text not null,
  created_at timestamptz not null default now()
);

alter table public.game_piggybanks enable row level security;
alter table public.game_piggybank_ledger enable row level security;
revoke all on public.game_piggybanks from anon, authenticated;
revoke all on public.game_piggybank_ledger from anon, authenticated;

-- Player donation: debit wallet + credit donation bank + append ledger atomically.
create or replace function public.game_piggybank_donate(p_amount bigint)
returns table(player_balance bigint, donation_balance bigint)
language plpgsql security definer set search_path=public
as $$
declare bank_balance bigint;
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;
  if p_amount is null or p_amount < 1 or p_amount > 1000000000 then
    raise exception 'invalid_amount';
  end if;

  update public.game_profiles
     set coins=coins-p_amount, updated_at=now()
   where id=auth.uid() and coins>=p_amount
   returning coins into player_balance;
  if not found then raise exception 'insufficient_coins'; end if;

  update public.game_piggybanks
     set balance=balance+p_amount, updated_at=now()
   where bank_type='donation'
   returning balance into bank_balance;

  insert into public.game_piggybank_ledger(bank_type,delta,player_id,actor_id,reason)
  values('donation',p_amount,auth.uid(),auth.uid(),'player_donation');

  donation_balance:=bank_balance;
  return next;
end;
$$;

-- Manager-only adjustment: credit, debit, or empty a bank. Every action is audited.
create or replace function public.game_piggybank_manage(
  p_bank text, p_action text, p_amount bigint default null
)
returns bigint
language plpgsql security definer set search_path=public
as $$
declare current_balance bigint; change_amount bigint; new_balance bigint;
begin
  if not public.game_is_manager() then raise exception 'not_authorized'; end if;
  if p_bank not in ('donation','loss') then raise exception 'invalid_bank'; end if;
  if p_action not in ('credit','debit','empty') then raise exception 'invalid_action'; end if;

  select balance into current_balance
    from public.game_piggybanks where bank_type=p_bank for update;
  if not found then raise exception 'bank_not_found'; end if;

  if p_action='empty' then
    change_amount:=current_balance;
    if change_amount=0 then return 0; end if;
    new_balance:=0;
  else
    if p_amount is null or p_amount<1 or p_amount>1000000000 then
      raise exception 'invalid_amount';
    end if;
    change_amount:=p_amount;
    if p_action='debit' and current_balance<change_amount then
      raise exception 'insufficient_bank_balance';
    end if;
    new_balance:=case when p_action='credit'
      then current_balance+change_amount else current_balance-change_amount end;
  end if;

  update public.game_piggybanks
     set balance=new_balance,updated_at=now()
   where bank_type=p_bank;

  insert into public.game_piggybank_ledger(bank_type,delta,actor_id,reason)
  values(p_bank,
    case when p_action='credit' then change_amount else -change_amount end,
    auth.uid(),
    case when p_action='empty' then 'manager_empty'
         when p_action='credit' then 'manager_credit' else 'manager_debit' end);

  return new_balance;
end;
$$;

-- Manager-only snapshot with recent history; players cannot read the loss bank.
create or replace function public.game_piggybank_admin_snapshot()
returns jsonb
language plpgsql security definer set search_path=public
as $$
declare result jsonb;
begin
  if not public.game_is_manager() then raise exception 'not_authorized'; end if;
  select jsonb_build_object(
    'balances',coalesce((
      select jsonb_object_agg(bank_type,balance)
      from public.game_piggybanks
    ),'{}'::jsonb),
    'transactions',coalesce((
      select jsonb_agg(jsonb_build_object(
        'id',l.id,'bank_type',l.bank_type,'delta',l.delta,
        'player',p.username,'actor',a.username,
        'reason',l.reason,'created_at',l.created_at
      ) order by l.id desc)
      from (
        select * from public.game_piggybank_ledger
        order by id desc limit 60
      ) l
      left join public.game_profiles p on p.id=l.player_id
      left join public.game_profiles a on a.id=l.actor_id
    ),'[]'::jsonb)
  ) into result;
  return result;
end;
$$;

-- Replace settlement so losing stakes are credited to the loss bank by PostgreSQL.
-- The result comes from the private server-generated round secret, never from the browser.
create or replace function public.game_finish_round(p_room uuid)
returns table(round_id uuid, winning_cup int, winners uuid[])
language plpgsql security definer set search_path=public
as $$
declare
  r public.game_rooms%rowtype;
  rr public.game_rounds%rowtype;
  outcome_value int;
  prize bigint;
  winner_ids uuid[];
  loser_ids uuid[];
  lost_total bigint;
begin
  if not public.game_is_active() then raise exception 'not_active'; end if;

  select * into r from public.game_rooms
   where id=p_room and status='playing' for update;
  if not found then raise exception 'room_not_playing'; end if;
  if r.owner_id<>auth.uid() and not public.game_is_manager() then
    raise exception 'not_room_owner';
  end if;

  select * into rr from public.game_rounds
   where room_id=p_room and status='open'
   order by round_no desc limit 1 for update;
  if not found then raise exception 'open_round_not_found'; end if;

  select s.outcome into outcome_value
    from public.game_round_secrets s where s.round_id=rr.id;
  if outcome_value is null then raise exception 'round_secret_missing'; end if;

  select coalesce(array_agg(user_id),'{}'::uuid[]) into winner_ids
    from public.game_room_players
   where room_id=p_room and ready and cup=outcome_value;

  select coalesce(array_agg(user_id),'{}'::uuid[]) into loser_ids
    from public.game_room_players
   where room_id=p_room and ready and cup<>outcome_value;

  prize:=floor(r.bet*r.multiplier);
  if cardinality(winner_ids)>0 then
    update public.game_profiles
       set coins=coins+prize,updated_at=now()
     where id=any(winner_ids);
    insert into public.game_coin_ledger(user_id,delta,reason,reference_id)
    select unnest(winner_ids),prize,'game_prize',p_room;
  end if;

  lost_total:=cardinality(loser_ids)::bigint*r.bet;
  if lost_total>0 then
    update public.game_piggybanks
       set balance=balance+lost_total,updated_at=now()
     where bank_type='loss';
    insert into public.game_piggybank_ledger(bank_type,delta,player_id,actor_id,reason)
    select 'loss',-r.bet,user_id,user_id,'game_loss'
      from public.game_room_players
     where room_id=p_room and ready and cup<>outcome_value;
  end if;

  update public.game_rounds
     set outcome=outcome_value,status='settled',settled_at=now()
   where id=rr.id;
  delete from public.game_round_secrets where round_id=rr.id;
  update public.game_rooms set status='finished',finished_at=now()
   where id=p_room;

  return query select rr.id,outcome_value,winner_ids;
end;
$$;

revoke all on function public.game_piggybank_donate(bigint) from public,anon;
revoke all on function public.game_piggybank_manage(text,text,bigint) from public,anon;
revoke all on function public.game_piggybank_admin_snapshot() from public,anon;
revoke all on function public.game_finish_round(uuid) from public,anon,authenticated;
grant execute on function public.game_piggybank_donate(bigint) to authenticated;
grant execute on function public.game_piggybank_manage(text,text,bigint) to authenticated;
grant execute on function public.game_piggybank_admin_snapshot() to authenticated;
grant execute on function public.game_finish_round(uuid) to authenticated;
