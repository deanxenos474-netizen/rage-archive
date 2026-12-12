-- ReRaged: which accounts get edit mode (owner, 12 Dec 2026). Replaces the old admin password.
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.
-- Nobody can add themselves: there is no insert/update rule, so rows can only be added here in the SQL editor.
create table if not exists public.admins (
  user_id uuid primary key references auth.users (id) on delete cascade
);
alter table public.admins enable row level security;
-- an account can only see whether IT is an admin
create policy "see your own admin row" on public.admins for select using (auth.uid() = user_id);

-- make the account with the username "admin" an admin
insert into public.admins (user_id)
select id from public.profiles where lower(username) = 'admin'
on conflict do nothing;

-- check: should show one row with the username admin
select p.username from public.admins a join public.profiles p on p.id = a.user_id;
