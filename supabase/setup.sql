-- Run once in the Supabase SQL Editor. Safe to run again.
-- A private bucket that only signed-in members can read. Nobody but the
-- nightly job's secret key can write to it: no insert or update policy exists.
insert into storage.buckets (id, name, public)
values ('members', 'members', false)
on conflict (id) do update set public = false;

drop policy if exists "Members can read" on storage.objects;
create policy "Members can read"
on storage.objects for select
to authenticated
using (
  bucket_id = 'members'
  and (select (auth.jwt() ->> 'is_anonymous')::boolean) is not true
);
