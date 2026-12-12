-- ReRaged accounts: song reminders and video/footage requests (owner, 12 Dec 2026).
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.

-- true when the logged-in account is in the admins table (used by the rules below)
create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public
as $$ select exists (select 1 from public.admins where user_id = auth.uid()) $$;

-- "Remind me when it's back": one row per account and song (song_id = the site's 12-character song id)
create table if not exists public.reminders (
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  song_id text not null check (song_id ~ '^[0-9a-f]{12}$'),
  created_at timestamptz not null default now(),
  last_sent date,                                   -- the broadcast date we last emailed about (set by the emailer)
  primary key (user_id, song_id)
);
alter table public.reminders enable row level security;
create policy "see your own reminders" on public.reminders for select using (auth.uid() = user_id);
create policy "add your own reminders" on public.reminders for insert with check (auth.uid() = user_id);
create policy "remove your own reminders" on public.reminders for delete using (auth.uid() = user_id);

-- what logged-in people send through the site's forms, so they can follow it
create table if not exists public.requests (
  id bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  kind text not null default 'footage' check (kind in ('footage', 'wrong', 'quality', 'channel')),
  about text not null check (length(about) <= 300),
  message text check (length(message) <= 3000),
  link text check (length(link) <= 500),
  status text not null default 'waiting' check (status in ('waiting', 'accepted', 'declined')),
  reply text check (length(reply) <= 1000),
  created_at timestamptz not null default now(),
  updated_at timestamptz
);
alter table public.requests enable row level security;
create policy "see your own requests, admins see all" on public.requests for select using (auth.uid() = user_id or public.is_admin());
create policy "send your own requests" on public.requests for insert with check (auth.uid() = user_id and status = 'waiting' and reply is null);
create policy "admins answer requests" on public.requests for update using (public.is_admin()) with check (public.is_admin());
