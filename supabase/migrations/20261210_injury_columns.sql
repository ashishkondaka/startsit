-- Injury fixes (Dec 2026): where each card's injury line came from, whether the club's final report is out,
-- and the v4 card (v3 plus every practice day). practice_log keeps each day's practice level, because NFL.com's
-- page only shows the newest report.
alter table public.cards add column if not exists injury_source text;
alter table public.cards add column if not exists injury_final boolean;
alter table public.cards add column if not exists state_v4 text;
create table if not exists public.practice_log (
  season  int  not null,
  week    int  not null,
  gsis_id text not null,
  team    text,
  day     date not null,
  status  text not null,
  primary key (season, week, gsis_id, day)
);
alter table public.practice_log enable row level security;
create policy "public read" on public.practice_log for select to anon, authenticated using (true);
create or replace view public.pending_cards with (security_invoker = true) as
select c.season, c.week, c.sleeper_id, c.name, c.state, c.state_hash, c.kickoff, c.state_v3, c.state_v4
from public.cards c
left join public.predictions p using (season, week, sleeper_id)
where p.state_hash is distinct from c.state_hash
   or p.model is distinct from coalesce(
        (select w.model from public.worker_status w order by w.last_seen desc limit 1), p.model);
