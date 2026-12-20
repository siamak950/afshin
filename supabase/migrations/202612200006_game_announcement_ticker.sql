create table if not exists public.game_announcements (
  id integer primary key check (id = 1),
  message text not null default '' check (char_length(message) <= 240),
  updated_at timestamptz not null default now()
);

alter table public.game_announcements enable row level security;

grant select, insert, update on public.game_announcements to authenticated;

drop policy if exists "Authenticated users can read game announcement" on public.game_announcements;
create policy "Authenticated users can read game announcement"
on public.game_announcements for select
to authenticated
using (true);

drop policy if exists "Managers can publish game announcement" on public.game_announcements;
create policy "Managers can publish game announcement"
on public.game_announcements for all
to authenticated
using (public.game_is_manager())
with check (public.game_is_manager());

insert into public.game_announcements(id, message)
values (1, '')
on conflict (id) do nothing;
