"use strict";

const $ = (id) => document.getElementById(id);
const store = {
  get: (k) => { try { return localStorage.getItem("startsit." + k); } catch { return null; } },
  set: (k, v) => { try { v == null ? localStorage.removeItem("startsit." + k) : localStorage.setItem("startsit." + k, v); } catch { /* private mode */ } },
};

const state = { user: null, season: null, week: null, leagues: [], leagueId: null, lineup: null, result: null, nextWeek: false, run: 0 };

/* ---------- small helpers ---------- */

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

async function api(path, options) {
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new Error("Can't reach the start/sit server. Check your connection and try again.");
  }
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) throw new Error((data && data.error) || `Something went wrong (HTTP ${res.status}).`);
  return data;
}

const pct = (p) => Math.round(p * 100) + "%";
const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;
const list = (names) => names.length <= 2 ? names.join(" and ") : names.slice(0, -1).join(", ") + ", and " + names[names.length - 1];
const SLOT_LABEL = { SUPER_FLEX: "SFLX", WRRB_FLEX: "W/R", REC_FLEX: "W/T", FLEX: "FLEX", IDP_FLEX: "IDP" };
const slotLabel = (s) => SLOT_LABEL[s] || s;

function face(p) {
  const el = h("div", { class: "face", "aria-hidden": "true" });
  const initials = (p.name || "?").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  const isTeam = p.pos === "DEF" || /^[A-Z]{2,3}$/.test(p.id);
  const src = isTeam
    ? `https://sleepercdn.com/images/team_logos/nfl/${String(p.id).toLowerCase()}.png`
    : `https://sleepercdn.com/content/nfl/players/thumb/${encodeURIComponent(p.id)}.jpg`;
  const img = h("img", { src, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
  img.addEventListener("error", () => { img.remove(); el.textContent = initials; });
  if (isTeam) el.classList.add("logo");
  el.append(img);
  return el;
}

function avatar(id) {
  if (!id) return h("div", { class: "avatar", "aria-hidden": "true" });
  const img = h("img", { class: "avatar", src: `https://sleepercdn.com/avatars/thumbs/${encodeURIComponent(id)}`, alt: "", referrerpolicy: "no-referrer" });
  img.addEventListener("error", () => img.replaceWith(h("div", { class: "avatar" })));
  return img;
}

function meta(parts) {
  const el = h("div", { class: "meta" });
  parts.filter(Boolean).forEach((part, i) => {
    if (i) el.append(h("span", { class: "dot" }, "·"));
    el.append(part);
  });
  return el;
}

function injuryChip(status) {
  if (!status) return null;
  const tone = /^(Out|IR|PUP|Sus|Doubtful)/i.test(status) ? "stop" : "warn";
  return h("span", { class: `chip ${tone}` }, status);
}

function prob(p) {
  if (p == null) return h("div", { class: "prob" });
  const tone = p >= 0.5 ? "" : p >= 0.3 ? " mid" : " low";
  const bar = h("i");
  bar.style.width = Math.max(3, Math.round(p * 100)) + "%";
  return h("div", { class: "prob" + tone, title: `P(START) ${p.toFixed(3)}` },
    h("div", { class: "pct" }, pct(p)),
    h("div", { class: "bar" }, bar));
}

function playerRow(slot, p, right, opts = {}) {
  const slotEl = h("div", { class: `slot ${opts.slotClass || ""}` }, slot);
  if (!p) {
    return h("div", { class: "row" }, slotEl, h("div", { class: "face", "aria-hidden": "true" }),
      h("div", { class: "who-cell" }, h("div", { class: "name empty-name" }, opts.emptyText || "Empty")), h("div", { class: "right" }, right));
  }
  return h("div", { class: "row" }, slotEl, face(p),
    h("div", { class: "who-cell" },
      h("div", { class: "name" }, p.name),
      meta([p.pos, p.team || "Free agent", p.opp, opts.extra])),
    h("div", { class: "right" }, right));
}

/* ---------- sign in ---------- */

function show(view) {
  $("view-signin").hidden = view !== "signin";
  $("view-team").hidden = view !== "team";
}

function signinError(message) {
  const el = $("signin-error");
  el.hidden = !message;
  el.textContent = message || "";
  $("username").setAttribute("aria-invalid", message ? "true" : "false");
}

async function signIn(username, { quiet } = {}) {
  const button = $("signin-button");
  signinError("");
  button.disabled = true;
  button.replaceChildren(h("span", { class: "spinner" }), "Finding your team");
  try {
    const data = await api(`/api/user?username=${encodeURIComponent(username)}`);
    if (!data.leagues.length) throw new Error(`${data.user.display_name} has no ${data.season} leagues on Sleeper.`);
    Object.assign(state, { user: data.user, season: data.season, week: data.week, weeks: data.weeks || null, leagues: data.leagues });
    store.set("username", data.user.username);
    renderAccount();
    const saved = store.get("league");
    selectLeague(data.leagues.some((l) => l.league_id === saved) ? saved : data.leagues[0].league_id);
    show("team");
  } catch (e) {
    show("signin");
    $("username").value = username;
    signinError(e.message);
    if (!quiet) $("username").focus();
  } finally {
    button.disabled = false;
    button.replaceChildren("Continue");
  }
}

function signOut() {
  state.run++;
  store.set("username", null);
  store.set("league", null);
  Object.assign(state, { user: null, leagues: [], leagueId: null, lineup: null, result: null });
  $("account").hidden = true;
  $("username").value = "";
  signinError("");
  show("signin");
  $("username").focus();
}

function renderAccount() {
  const el = $("account");
  el.hidden = false;
  el.replaceChildren(avatar(state.user.avatar), h("span", { class: "who" }, state.user.display_name),
    h("button", { class: "link", type: "button", onclick: signOut }, "Sign out"));
}

/* ---------- team ---------- */

function renderLeagues() {
  const nav = $("leagues");
  nav.hidden = state.leagues.length < 2;
  nav.replaceChildren(...state.leagues.map((l) =>
    h("button", { class: "pill", type: "button", "aria-pressed": String(l.league_id === state.leagueId), title: l.name,
      onclick: () => selectLeague(l.league_id) }, l.name)));
}

async function selectLeague(leagueId) {
  const run = ++state.run;
  Object.assign(state, { leagueId, lineup: null, result: null });
  store.set("league", leagueId);
  renderLeagues();
  const league = state.leagues.find((l) => l.league_id === leagueId);
  $("team").replaceChildren(teamHead(league.name, ""), skeleton(9));
  try {
    const lineup = await api(`/api/lineup?user_id=${state.user.user_id}&league_id=${leagueId}`);
    if (run !== state.run) return;
    state.lineup = lineup;
    renderLineup();
  } catch (e) {
    if (run !== state.run) return;
    $("team").replaceChildren(teamHead(league.name, ""), problem(e.message, () => selectLeague(leagueId)));
  }
}

function skeleton(rows) {
  const card = h("div", { class: "card skeleton", "aria-busy": "true", "aria-label": "Loading lineup" });
  for (let i = 0; i < rows; i++) card.append(h("div", { class: "row" }, h("div"), h("div"), h("div"), h("div")));
  return card;
}

function problem(message, retry) {
  return h("div", { class: "banner problem", role: "alert" },
    h("p", null, message, " ", retry && h("button", { class: "link", type: "button", onclick: retry }, "Try again")));
}

function teamHead(title, sub, actions) {
  return h("div", { class: "team-head" },
    h("div", null, h("h1", null, title), sub && h("p", { class: "sub" }, sub)),
    actions && h("div", { class: "actions" }, actions));
}

function weekToggle(disabled) {
  if (!state.week || state.week >= 18 || (state.weeks && !state.weeks.includes(state.week + 1))) return null;
  const option = (label, next) => h("button", { type: "button", "aria-pressed": String(state.nextWeek === next), disabled,
    onclick: () => { if (state.nextWeek !== next) { state.nextWeek = next; state.result = null; renderLineup(); } } }, label);
  return h("div", { class: "seg", role: "group", "aria-label": "Week to analyze" }, option("This week", false), option("Next week", true));
}

function headFor(lineup, button) {
  const lg = lineup.league;
  const title = lineup.team_name || lg.name;
  const sub = [lineup.team_name ? lg.name : null, lg.teams && `${lg.teams} teams`, lg.scoring].filter(Boolean).join(" · ");
  return teamHead(title, sub, [weekToggle(button.disabled), button]);
}

function renderLineup() {
  const lineup = state.lineup;
  const button = h("button", { class: "btn primary", type: "button", onclick: analyze }, "Analyze lineup");
  const starters = h("div", { class: "card fade-in" }, lineup.starters.map((s) =>
    playerRow(slotLabel(s.slot), s.player, s.player && injuryChip(s.player.injury), { slotClass: s.slot })));
  const bench = h("div", { class: "card fade-in" }, lineup.bench.map((p) =>
    playerRow(p.where || "BN", p, injuryChip(p.injury))));
  $("team").replaceChildren(
    headFor(lineup, button),
    h("div", { id: "status" }),
    h("div", { class: "section-title" }, "Current lineup", h("small", null, "as set on Sleeper")),
    starters,
    lineup.bench.length ? h("div", { class: "section-title" }, "Bench") : null,
    lineup.bench.length ? bench : null,
    h("p", { class: "fineprint" }, "Analyze scores your roster and every unrostered player in this league, then fills each slot with the highest P(START). Kickers, defenses and IDP slots are shown but not modeled."));
}

/* ---------- analyze ---------- */

async function analyze() {
  const run = ++state.run;
  const lineup = state.lineup;
  const button = h("button", { class: "btn primary", type: "button", disabled: true }, h("span", { class: "spinner" }), "Analyzing");
  $("team").querySelector(".team-head").replaceWith(headFor(lineup, button));
  const stage = h("div", { class: "stage" }, "Starting");
  const fill = h("i");
  fill.style.width = "4%";
  $("status").replaceChildren(h("div", { class: "banner progress fade-in", role: "status", "aria-live": "polite" },
    h("span", { class: "spinner" }), h("div", { class: "grow" }, stage, h("div", { class: "track" }, fill))));

  try {
    const body = { user_id: state.user.user_id, league_id: state.leagueId };
    if (state.nextWeek) body.week = state.week + 1;
    const { job, result } = await api("/api/analyze", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (run !== state.run) return;
    if (result) { state.result = result; renderResult(); return; }   // hosted site: scores are ready-made, no waiting
    let step = 0;
    for (;;) {
      await new Promise((r) => setTimeout(r, 600));
      if (run !== state.run) return;
      const s = await api(`/api/job?id=${job}`);
      if (run !== state.run) return;
      if (s.status === "error") throw new Error(s.error);
      if (s.status === "done") { state.result = s.result; renderResult(); return; }
      if (stage.textContent !== s.stage) { stage.textContent = s.stage; step++; }
      fill.style.width = (s.total ? 40 + 55 * (s.done / s.total) : Math.min(38, 6 + step * 10)) + "%";
    }
  } catch (e) {
    if (run !== state.run) return;
    renderLineup();
    $("status").replaceChildren(problem(e.message, analyze));
  }
}

function summaryBanner(r) {
  const s = r.summary;
  const starts = r.lineup.filter((l) => l.status === "start").map((l) => l.pick.name);
  let title, text = [], good = false;
  if (s.open === 0) {
    title = "Every slot is locked";
    text.push(`All of your Week ${r.week} starters have already kicked off, so there is nothing left to change.`);
  } else if (s.changes === 0) {
    title = "Your lineup is set";
    good = true;
    text.push(`The model would start the same players you already have in for Week ${r.week}.`);
  } else {
    title = `${plural(s.changes, "change")} recommended`;
    text.push(`Start ${list(starts)}.` + (s.sit.length ? ` Sit ${list(s.sit)}.` : ""));
  }
  if (s.open > 0 && s.locked) text.push(`${plural(s.locked, "slot is", "slots are")} locked because the game has started.`);
  if (s.empty) text.push(`${plural(s.empty, "slot has", "slots have")} no healthy player to fill it.`);
  if (s.upgrades) text.push(`${plural(s.upgrades, "available player")} would be an upgrade; see the Add suggestions below.`);
  return h("div", { class: "banner fade-in" + (good ? " good" : "") }, h("h2", null, title), h("p", null, text.join(" ")));
}

function renderResult() {
  const r = state.result, lineup = state.lineup;
  const button = h("button", { class: "btn", type: "button", onclick: analyze }, "Analyze again");
  const l4 = (p) => p.l4 != null ? `${p.l4.toFixed(1)} PPR/g last 4` : null;

  const rows = [];
  for (const l of r.lineup) {
    const p = l.pick;
    const chips = [];
    if (p && p.injury) chips.push(injuryChip(p.injury));
    if (l.status === "start") chips.push(h("span", { class: "chip go" }, "Start"));
    if (l.status === "locked") chips.push(h("span", { class: "chip optional" }, "Locked"));
    if (l.status === "unmodeled") chips.push(h("span", { class: "chip optional" }, "Not modeled"));
    rows.push(playerRow(slotLabel(l.slot), p, [chips, l.modeled ? prob(p && p.p) : null],
      { slotClass: l.slot, extra: p && l4(p), emptyText: l.modeled ? "No healthy player for this slot" : "Empty" }));
    if (l.upgrade) {
      const u = l.upgrade, f = u.player;
      rows.push(h("div", { class: "row sub-row" },
        h("span", { class: "chip info" }, "Add"),
        h("div", { class: "who-cell" },
          h("div", { class: "name" }, f.name),
          meta([f.pos, f.team, f.opp, "available in your league", f.injury])),
        h("div", { class: "right" },
          h("span", { class: "chip go", title: "Gain in P(START) over the player above" }, `+${Math.round(u.gain * 100)} pts`),
          prob(f.p))));
    }
  }

  const benchRows = r.bench.map((p) => {
    const chips = [];
    if (p.injury && !p.note) chips.push(injuryChip(p.injury));
    if (p.note) chips.push(h("span", { class: "chip" }, p.note));
    if (p.was_starting) chips.push(h("span", { class: "chip stop" }, "Sit"));
    return playerRow(p.where || "BN", p, [chips, prob(p.p)], { extra: l4(p) });
  });

  const available = r.available.flatMap((g) => g.players.map((p) =>
    playerRow(p.pos, p, [injuryChip(p.injury), prob(p.p)], { slotClass: p.pos, extra: l4(p) })));

  const how = { gbm: "gradient boosting", llm: "a fine-tuned language model", blend: "the average of gradient boosting and a fine-tuned language model" }[r.ranker];
  const time = r.scores_at
    ? "scores from " + new Date(r.scores_at * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })
    : "updated " + new Date(r.generated_at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  $("team").replaceChildren(
    headFor(lineup, button),
    h("div", { id: "status" }, r.note ? h("div", { class: "banner note fade-in" }, h("p", null, r.note)) : null),
    summaryBanner(r),
    h("div", { class: "section-title" }, `Recommended lineup · Week ${r.week}`, h("small", null, "chance of a starter-level week")),
    h("div", { class: "card fade-in" }, rows),
    benchRows.length ? h("div", { class: "section-title" }, "Bench") : null,
    benchRows.length ? h("div", { class: "card fade-in" }, benchRows) : null,
    available.length ? h("div", { class: "section-title" }, "Best available", h("small", null, `top of ${r.summary.free_agents_scored} unrostered players`)) : null,
    available.length ? h("div", { class: "card fade-in" }, available) : null,
    h("p", { class: "fineprint" }, `The percentage is P(START): the model's estimate that the player finishes as a weekly starter at his position in a 12-team PPR league (top 12 QB and TE, top 24 RB and WR). Each slot gets the highest-rated eligible player, most restrictive slots first.`),
    r.scoring && r.scoring !== "PPR" ? h("p", { class: "fineprint" }, `This league uses ${r.scoring === "Custom scoring" ? "custom scoring" : r.scoring + " scoring"}. The model was trained on full PPR, so treat close calls here with extra care.`) : null,
    h("p", { class: "fineprint" }, `${r.season} Week ${r.week} · ranked by ${how} · ${time}. Sleeper's public data can't tell free agents from players on waivers, so an Add may need a waiver claim.`));
  window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

/* ---------- start ---------- */

$("signin-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const username = $("username").value.trim().replace(/^@/, "");
  if (!username) { signinError("Enter your Sleeper username."); $("username").focus(); return; }
  signIn(username);
});
$("username").addEventListener("input", () => signinError(""));

const remembered = store.get("username");
show("signin");
if (remembered) { $("username").value = remembered; signIn(remembered, { quiet: true }); }
else $("username").focus();
