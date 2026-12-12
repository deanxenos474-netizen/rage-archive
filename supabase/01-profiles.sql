-- ReRaged accounts: one profile per account, holding the username (owner, 12 Dec 2026).
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.
create table if not exists public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  username text not null check (username ~ '^[A-Za-z0-9_]{3,20}$'),
  created_at timestamptz not null default now()
);
-- usernames are unique whatever the capitals (Dean and dean can't both exist)
create unique index if not exists profiles_username_unique on public.profiles (lower(username));

alter table public.profiles enable row level security;
-- anyone may see usernames (needed to check one is free, and to show them later)
create policy "usernames are public" on public.profiles for select using (true);
-- you can only create and change your own profile
create policy "create your own profile" on public.profiles for insert with check (auth.uid() = id);
create policy "change your own profile" on public.profiles for update using (auth.uid() = id) with check (auth.uid() = id);
