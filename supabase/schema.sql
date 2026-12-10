-- startsit: weekly fantasy start/sit + free-agent recommendations
-- Writers (GitHub Actions job, laptop worker) use the secret key and bypass RLS.
-- The website uses the publishable key: read-only on public tables, plus track_user().

create table public.tracked_users (
  username        text primary key check (username ~ '^[a-z0-9_.-]{1,40}$'),
  sleeper_user_id text not null check (sleeper_user_id ~ '^[0-9]{1,25}$'),
  added_at        timestamptz not null default now(),
  last_seen       timestamptz not null default now()
);

create table public.projections (
  season        int  not null,
  week          int  not null,
  sleeper_id    text not null,
  name          text,
  position      text,
  team          text,
  opponent      text,
  injury_status text,
  stats         jsonb not null,
  pts_ppr       real,
  pts_half_ppr  real,
  pts_std       real,
  updated_at    timestamptz not null default now(),
  primary key (season, week, sleeper_id)
);

create table public.players (
  sleeper_id    text primary key,
  name          text not null,
  position      text,
  team          text,
  injury_status text,
  search_rank   int,
  updated_at    timestamptz not null default now()
);

create table public.cards (
  season        int  not null,
  week          int  not null,
  sleeper_id    text not null,
  gsis_id       text,
  name          text,
  position      text,
  team          text,
  opp           text,
  kickoff       timestamptz,
  injury_status text,
  state         text not null,
  state_hash    text not null,
  built_at      timestamptz not null default now(),
  primary key (season, week, sleeper_id)
);

create table public.predictions (
  season       int  not null,
  week         int  not null,
  sleeper_id   text not null,
  state_hash   text not null,
  model        text,
  p_start      real not null check (p_start between 0 and 1),
  tier         real,
  predicted_at timestamptz not null default now(),
  primary key (season, week, sleeper_id),
  foreign key (season, week, sleeper_id) references public.cards on delete cascade
);

-- cards that have no prediction yet, or whose card changed (new injury news etc.) since it was scored

create table public.job_runs (
  id          bigint generated always as identity primary key,
  kind        text not null,
  season      int,
  week        int,
  started_at  timestamptz not null default now(),
  finished_at timestamptz,
  ok          boolean,
  cards       int,
  projections int,
  message     text
);

create table public.worker_status (
  worker      text primary key,
  model       text,
  last_seen   timestamptz not null default now(),
  last_scored int,
  message     text
);

create index cards_week_idx on public.cards (season, week);
create index projections_week_idx on public.projections (season, week);
create index predictions_week_idx on public.predictions (season, week);

alter table public.tracked_users enable row level security;
alter table public.projections   enable row level security;
alter table public.players       enable row level security;
alter table public.cards         enable row level security;
alter table public.predictions   enable row level security;
alter table public.job_runs      enable row level security;
alter table public.worker_status enable row level security;

create policy "public read" on public.projections   for select to anon, authenticated using (true);
create policy "public read" on public.players       for select to anon, authenticated using (true);
create policy "public read" on public.cards         for select to anon, authenticated using (true);
create policy "public read" on public.predictions   for select to anon, authenticated using (true);
create policy "public read" on public.job_runs      for select to anon, authenticated using (true);
create policy "public read" on public.worker_status for select to anon, authenticated using (true);
-- tracked_users: no direct access for the website; it registers usernames only through track_user()

create or replace function public.track_user(p_username text, p_user_id text)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  if lower(p_username) !~ '^[a-z0-9_.-]{1,40}$' or p_user_id !~ '^[0-9]{1,25}$' then
    raise exception 'invalid Sleeper user';
  end if;
  insert into public.tracked_users (username, sleeper_user_id)
  values (lower(p_username), p_user_id)
  on conflict (username) do update set last_seen = now(), sleeper_user_id = excluded.sleeper_user_id;
end;
$$;

revoke all on function public.track_user(text, text) from public;
grant execute on function public.track_user(text, text) to anon, authenticated;

-- How the model did on each finished week (written by the cloud job, pipeline/grade.py).
create table public.week_grades (
  season        int not null,
  week          int not null,
  players       int not null,
  starters      int not null,
  model_correct int not null,
  proj_correct  int not null,
  model         text,
  graded_at     timestamptz not null default now(),
  primary key (season, week)
);

create table public.graded_calls (
  season      int not null,
  week        int not null,
  sleeper_id  text not null,
  position    text not null,
  model       text,
  p_start     real not null,
  proj_ppr    real,
  actual_ppr  real,
  pos_rank    int,
  was_starter boolean not null,
  model_call  boolean not null,
  proj_call   boolean not null,
  primary key (season, week, sleeper_id)
);

alter table public.week_grades enable row level security;
alter table public.graded_calls enable row level security;
create policy "public read" on public.week_grades for select to anon, authenticated using (true);
create policy "public read" on public.graded_calls for select to anon, authenticated using (true);

-- v3 cards: the same player card with outside opinions (Sleeper, ESPN, FantasyPros) added. The worker sends
-- state_v3 when its model was trained on that format (CARD_FORMAT=3 in config.env), otherwise state.
alter table public.cards add column if not exists state_v3 text;

-- One row per model per held-out test (written by local/retrain.py; rendered into MODELS.md by the cloud job).
create table public.model_runs (
  id              bigint generated always as identity primary key,
  version         text not null,
  model           text not null,
  card_format     int,
  sources         text,
  train_cards     int,
  trained_through text,
  test_weeks      text not null,
  test_players    int not null,
  accuracy        real not null,
  auc             real,
  in_use          boolean,
  note            text,
  tested_at       timestamptz not null default now()
);
alter table public.model_runs enable row level security;
create policy "public read" on public.model_runs for select to anon, authenticated using (true);

-- Cards the laptop worker still has to score: new or changed since they were scored, or scored by a
-- different model than the one the worker now uses (it writes its model to worker_status at the start of each run).
create view public.pending_cards with (security_invoker = true) as
select c.season, c.week, c.sleeper_id, c.name, c.state, c.state_hash, c.kickoff, c.state_v3
from public.cards c
left join public.predictions p using (season, week, sleeper_id)
where p.state_hash is distinct from c.state_hash
   or p.model is distinct from coalesce(
        (select w.model from public.worker_status w order by w.last_seen desc limit 1), p.model);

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
