import * as F from "./forecast.js";

const $ = (id) => document.getElementById(id);
const API = "https://api.themeparks.wiki/v1/entity";
const SVG = "http://www.w3.org/2000/svg";
const HEAT = [10, 20, 30, 45, 60, 75];

const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids.filter((k) => k !== null && k !== undefined));
  return n;
};
const svg = (tag, attrs, ...kids) => {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  n.append(...kids);
  return n;
};
const clockFormat = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", timeZone: "UTC" });
const hourFormat = new Intl.DateTimeFormat(undefined, { hour: "numeric", timeZone: "UTC" });
const minutesText = (m) => clockFormat.format(new Date(m * 60000));
const slotText = (s) => minutesText(F.SLOT0 + s * F.STEP);
const dayText = (d, o) => new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...o }).format(new Date(`${d}T12:00:00Z`));
const heat = (v) => { const i = HEAT.findIndex((h) => v < h); return i < 0 ? HEAT.length : i; };
const shown = (v) => (v === null || v === undefined ? "–" : String(F.round5(v)));

const state = { data: null, past: null, trees: null, day: 0, slot: 4, follow: false, open: null, live: null, weather: {} };

/* ---------- live waits ---------- */

const store = {
  read(date) { try { const v = JSON.parse(localStorage.getItem("seen")); return v?.date === date ? v.waits : {}; } catch { return {}; } },
  write(date, waits) { try { localStorage.setItem("seen", JSON.stringify({ date, waits })); } catch { /* private mode */ } },
};
const getJSON = async (url) => {
  const r = await fetch(url, { signal: AbortSignal.timeout(20000) });
  if (!r.ok) throw new Error(`${r.status} from ${new URL(url).host}`);
  return r.json();
};

let histories = [], historyAt = 0, busy = false;

/** Fetch live waits when today is one of the forecast days and the parks are open. */
async function refreshLive() {
  if (!state.data || busy) return;
  const { date, minutes } = F.parisNow(), now = F.slotOf(minutes);
  const i = state.data.days.findIndex((d) => d.date === date);
  const day = state.data.days[i];
  if (!day || now < day.hours[0][0] - 4 || now >= Math.max(day.hours[0][1], day.hours[1][1])) { state.live = null; return showStatus(); }
  busy = true;
  const { rides, parks } = state.data;
  try {
    if (Date.now() - historyAt > 15 * 60000) {
      const got = await Promise.allSettled(parks.map((p) => getJSON(`${API}/${p.id}/history?date=${date}`)));
      if (got.some((g) => g.status === "fulfilled")) { histories = got.map((g, k) => (g.status === "fulfilled" ? g.value : histories[k])); historyAt = Date.now(); }
    }
    const feeds = await Promise.all(parks.map((p) => getJSON(`${API}/${p.id}/live`)));
    const current = F.liveNow(feeds, rides);
    const kept = store.read(date);
    rides.forEach((r, k) => { (kept[r.id] ??= {})[now] = current[k].wait; });
    store.write(date, kept);
    const seen = F.seenFromHistory(histories, rides, date, now);
    rides.forEach((r, k) => { for (const [s, w] of Object.entries(kept[r.id] ?? {})) if (+s <= now) seen[k][s] = w; });
    const out = F.reforecast(state.trees, state.data.range, day.plan, seen, now, rides.map((r) => r.park), day.hours, !!day.holiday, day.weekend);
    state.live = { index: i, now, seen, current, ...out, at: minutes, failed: false };
  } catch (e) {
    console.warn("live waits:", e.message);
    if (state.live && state.live.index === i && now - state.live.now <= 2) state.live.failed = true;
    else state.live = { failed: true, index: -1 };
  } finally { busy = false; }
  if (state.follow && state.day === i) state.slot = now;
  showStatus();
  if (!$("plan").hidden) renderPlan();
}

function showStatus() {
  const s = $("status"), L = state.live;
  const live = L && L.index >= 0;
  s.className = live && !L.failed ? "status live" : "status";
  if (live) s.textContent = L.failed ? `Live waits stopped at ${minutesText(L.at)}` : `Live, updated ${minutesText(L.at)}`;
  else if (L?.failed) s.textContent = "Live waits unavailable, showing the plan";
  else {
    const built = state.data.built.slice(0, 10), age = Math.round((Date.parse(F.parisNow().date) - Date.parse(built)) / 864e5);
    s.textContent = age > 2 ? `Plan is ${age} days old` : `Plan made ${dayText(built, { day: "numeric", month: "short" })}`;
  }
}

/* ---------- one ride's numbers for the chosen day ---------- */

const isLive = () => state.live && state.live.index === state.day;

function ride(r) {
  const d = state.data.days[state.day], L = isLive() ? state.live : null;
  const pick = (a, b) => a[r].map((v, s) => (L && s <= L.now ? null : L ? b[r][s] : v));
  return {
    forecast: pick(d.plan, L?.value), low: pick(d.low, L?.low), high: pick(d.high, L?.high),
    actual: L ? L.seen[r] : null, current: L ? L.current[r] : null, plan: d.plan[r],
  };
}
const valueAt = (q, s) => (q.actual && s <= state.live.now ? q.actual[s] : q.forecast[s]);

/* ---------- forecast tab ---------- */

function renderDays() {
  const today = F.parisNow().date;
  $("days").replaceChildren(...state.data.days.map((d, i) => (d.date < today ? null : el("button", {
    ariaPressed: String(i === state.day), onclick: () => chooseDay(i),
  }, d.date === today ? "Today" : dayText(d.date, { weekday: "short" }), el("small", { textContent: dayText(d.date, { day: "numeric", month: "short" }) })))).filter(Boolean));
  $("days").querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest", inline: "center" });
}

function chooseDay(i) {
  state.day = i;
  const d = state.data.days[i], open = Math.min(d.hours[0][0], d.hours[1][0]), close = Math.max(d.hours[0][1], d.hours[1][1]);
  const slider = $("slider");
  slider.min = Math.max(0, open - 4); slider.max = Math.min(F.NSLOT, close) - 1;
  const { date, minutes } = F.parisNow(), now = F.slotOf(minutes);
  state.follow = d.date === date && now >= +slider.min && now <= +slider.max;      // today: keep to the current time
  state.slot = state.follow ? now : Math.min(+slider.max, Math.max(+slider.min, open));
  history.replaceState(null, "", `?day=${d.date}`);
  loadWeather(d.date);
  renderDays();
  renderPlan();
}

function chooseSlot(s, follow = false) {
  const { min, max } = $("slider");
  state.slot = Math.min(+max, Math.max(+min, s));
  state.follow = follow;
  renderPlan();
}

async function loadWeather(date) {
  if (state.weather[date]) return;
  try {
    const w = await getJSON(`https://api.open-meteo.com/v1/forecast?latitude=48.87&longitude=2.78&hourly=temperature_2m,precipitation_probability&start_date=${date}&end_date=${date}&timezone=Europe/Paris`);
    state.weather[date] = w.hourly;
    if (state.data.days[state.day].date === date) renderContext();
  } catch { /* the page works without weather */ }
}

function renderContext() {
  const d = state.data.days[state.day], [a, b] = d.hours, span = (h) => `${slotText(h[0])} to ${slotText(h[1])}`;
  const kind = d.holiday ?? (d.since_holiday <= 7 ? `Ordinary day, ${d.since_holiday} day${d.since_holiday > 1 ? "s" : ""} after school holidays` : "Ordinary day");
  const hours = String(a) === String(b) ? `Both parks ${span(a)}` : `Disneyland Park ${span(a)}, Adventure World ${span(b)}`;
  const w = state.weather[d.date], h = Math.floor((F.SLOT0 + state.slot * F.STEP) / 60);
  const sky = w ? ` ${Math.round(w.temperature_2m[h])}°C, ${w.precipitation_probability[h] ?? 0}% chance of rain at ${slotText(state.slot)}.` : "";
  $("context").textContent = `${kind}. ${hours}${d.hours_known ? "" : " (assumed)"}.${sky}`;
}

function strip(q, from, to) {
  const n = to - from, g = svg("svg", { class: "strip", viewBox: `0 0 ${n * 4} 14`, preserveAspectRatio: "none", "aria-hidden": "true" });
  for (let s = from; s < to; s++) {
    const v = valueAt(q, s);
    g.append(svg("rect", { x: (s - from) * 4, y: 3, width: 3.3, height: 8, fill: v === null ? "var(--line)" : `var(--h${heat(v)})` }));
  }
  g.append(svg("rect", { x: (state.slot - from) * 4, y: 0, width: 3.3, height: 14, fill: "none", stroke: "var(--ink)", "stroke-width": 2, "vector-effect": "non-scaling-stroke" }));
  return g;
}

function renderPlan() {
  const { data } = state, d = data.days[state.day], L = isLive() ? state.live : null, s = state.slot;
  const from = +$("slider").min, to = +$("slider").max + 1;
  $("slider").value = s;
  $("slider").setAttribute("aria-valuetext", slotText(s));
  $("time").textContent = slotText(s);
  $("now").hidden = !L || state.follow;
  $("timenote").textContent = L && s === L.now ? "Posted waits right now" : L && s < L.now ? "What was posted then"
    : s < d.hours[0][0] ? "Before opening: Extra Magic Hours, hotel guests only" : L ? "Forecast, updated from live waits" : "Forecast";
  renderContext();

  const rows = data.rides.map((r, i) => {
    const q = ride(i), wait = valueAt(q, s), day = d.plan[i].filter((v) => v !== null);
    const mean = day.reduce((a, b) => a + b, 0) / Math.max(1, day.length);
    return { r, i, q, wait, mean };
  }).filter((x) => !(x.i in d.closed) && ($("park").value === "" || +$("park").value === x.r.park));
  const last = (v) => (v === null ? 1e9 : v), order = {
    busy: (a, b) => b.mean - a.mean, short: (a, b) => last(a.wait) - last(b.wait),
    value: (a, b) => last(a.wait === null ? null : a.wait - a.mean) - last(b.wait === null ? null : b.wait - b.mean),
  };
  rows.sort(order[$("sort").value]);

  $("rides").replaceChildren(...rows.map(({ r, i, q, wait }) => {
    const [open, close] = d.hours[r.park];
    const best = F.bestHour(q.forecast, Math.max(open, L ? L.now + 1 : 0), close);
    const down = L && q.current.status === "DOWN", shut = L && s === L.now && wait === null && !down;
    const small = down && s === L.now ? "down now" : wait === null ? (shut ? "closed now" : q.plan.findIndex((v) => v !== null) > s ? `usually from ${slotText(q.plan.findIndex((v) => v !== null))}` : "usually closed") : "min";
    const range = q.forecast[s] !== null && q.forecast[s] !== undefined ? `Likely ${shown(q.low[s])} to ${shown(q.high[s])}. ` : "";
    const meta = el("div", { className: "meta" }, down && s !== L.now ? el("span", { className: "flag", textContent: "Down now. " }) : null,
      range, best ? `Best hour from ${slotText(best.slot)} (about ${shown(best.wait)} min)` : "");
    const small2 = el("small", { textContent: small });
    if (wait === null) small2.style.whiteSpace = "normal";
    const b = el("button", { ariaExpanded: String(state.open === i), onclick: () => { state.open = state.open === i ? null : i; renderPlan(); } },
      el("div", { className: "wait" }, el("strong", { textContent: shown(wait) }), small2),
      el("div", {}, el("div", { className: "name", textContent: r.name }), meta, strip(q, from, to)));
    b.dataset.ride = i;
    return el("li", { className: "ride" }, b, state.open === i ? detail(i, q, from, to) : null);
  }));

  const shut = Object.entries(d.closed).filter(([i]) => $("park").value === "" || +$("park").value === data.rides[i].park);
  const others = d.closed_other.filter((x) => $("park").value === "" || $("park").value === "0");
  $("closed").replaceChildren(...(shut.length + others.length ? [el("strong", { textContent: "Closed this day" }), el("ul", {}, ...shut.map(([i, src]) =>
    el("li", {}, data.rides[i].name, src ? " (" : ", not open in the last three weeks", src ? el("a", { href: src, textContent: "source" }) : null, src ? ")" : "")), ...others.map((x) => el("li", {}, x.name, " (", el("a", { href: x.source, textContent: "source" }), ")")))] : []));
}

/* ---------- day chart ---------- */

function detail(i, q, from, to) {
  const d = state.data.days[state.day], H = 220, m = { l: 34, r: 8, t: 12, b: 24 };
  let W = 640;
  const similar = d.similar.map((x) => ({ date: x, waits: state.past?.days[x]?.waits[i] ?? [] }));
  const top = Math.max(30, ...q.high.filter((v) => v !== null), ...(q.actual ?? []).filter((v) => v !== null), ...similar.flatMap((x) => x.waits.filter((v) => v !== null)));
  const max = Math.ceil(top / 30) * 30, X = (s) => m.l + ((s - from + 0.5) / (to - from)) * (W - m.l - m.r), Y = (v) => H - m.b - (v / max) * (H - m.t - m.b);
  const path = (pts) => { let out = "", pen = false; for (const p of pts) { if (p === null) pen = false; else { out += `${pen ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`; pen = true; } } return out; };
  const line = (row, attrs) => svg("path", { d: path(row.map((v, s) => (v === null || v === undefined || s < from || s >= to ? null : [X(s), Y(v)]))), fill: "none", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", ...attrs });
  const c = svg("svg", { class: "chart", tabindex: 0, role: "img", "aria-label": `${state.data.rides[i].name}: wait through the day. Use the arrow keys, or the table below.` });
  const box = el("div", { className: "detail" });

  const draw = () => {
    W = Math.max(240, box.clientWidth - 28);           // one unit is one pixel, so text is never stretched
    c.setAttribute("viewBox", `0 0 ${W} ${H}`);
    c.replaceChildren();
    const label = (x, y, t, anchor) => { const n = svg("text", { "text-anchor": anchor, x, y }); n.textContent = t; return n; };
    for (let v = 0; v <= max; v += max > 90 ? 60 : 30) c.append(svg("line", { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: "var(--line)", "vector-effect": "non-scaling-stroke" }), label(m.l - 6, Y(v) + 4, v, "end"));
    const every = W < 420 ? 12 : 8;
    for (let s = 2; s < to; s += every) if (s >= from) c.append(label(X(s), H - 6, hourFormat.format(new Date((F.SLOT0 + s * F.STEP) * 60000)), "middle"));
    for (const x of similar) c.append(svg("path", { d: path(x.waits.map((v, h) => { const s = h * 4; return v === null || s < from || s >= to ? null : [X(s - 0.5), Y(v)]; })), fill: "none", stroke: "var(--context)", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }));
    const band = q.high.map((v, s) => (v === null || s < from || s >= to ? null : s)).filter((s) => s !== null);
    for (let a = 0; a < band.length;) {
      let b = a; while (band[b + 1] === band[b] + 1) b++;
      const run = band.slice(a, b + 1);
      c.append(svg("path", { d: `${path(run.map((s) => [X(s), Y(q.high[s])]))}${path([...run].reverse().map((s) => [X(s), Y(q.low[s])])).replace("M", "L")}Z`, fill: "var(--forecast)", opacity: 0.18 }));
      a = b + 1;
    }
    c.append(line(q.forecast, { stroke: "var(--forecast)", "vector-effect": "non-scaling-stroke" }));
    if (q.actual) c.append(line(q.actual.map((v, s) => (s <= state.live.now ? v : null)), { stroke: "var(--actual)", "vector-effect": "non-scaling-stroke" }));
    c.append(svg("line", { class: "cross", x1: X(state.slot), x2: X(state.slot), y1: m.t, y2: H - m.b, stroke: "var(--ink-2)", "vector-effect": "non-scaling-stroke" }));
  };

  let at = state.slot;
  const show = (s, x, y) => {
    at = Math.min(to - 1, Math.max(from, s));
    c.querySelector(".cross")?.setAttribute("x1", X(at)); c.querySelector(".cross")?.setAttribute("x2", X(at));
    const row = (v, t) => el("div", {}, el("b", { textContent: v }), " ", el("span", { textContent: t }));
    const past = similar.map((k) => k.waits[Math.floor((at + 2) / 4)]).filter((v) => v !== null && v !== undefined).sort((a, b) => a - b);
    const done = q.actual && at <= state.live.now;
    $("tip").replaceChildren(el("div", {}, el("span", { textContent: slotText(at) })),
      done ? row(q.actual[at] === null ? "Not running" : `${q.actual[at]} min`, "posted") : row(`${shown(q.forecast[at])} min`, "forecast"),
      ...(!done && q.forecast[at] !== null ? [row(`${shown(q.low[at])} to ${shown(q.high[at])}`, "likely range")] : []),
      ...(past.length ? [row(`${past[0]} to ${past[past.length - 1]}`, "on similar days")] : []));
    const t = $("tip"); t.hidden = false;
    t.style.left = `${Math.min(innerWidth - t.offsetWidth - 8, Math.max(8, x - t.offsetWidth / 2))}px`;
    t.style.top = `${Math.max(8, y - t.offsetHeight - 14)}px`;
  };
  const hide = () => { $("tip").hidden = true; };
  const toSlot = (e) => { const b = c.getBoundingClientRect(); return Math.floor((((e.clientX - b.left) / b.width) * W - m.l) / (W - m.l - m.r) * (to - from)) + from; };
  c.addEventListener("pointermove", (e) => show(toSlot(e), e.clientX, c.getBoundingClientRect().top + 30));
  c.addEventListener("pointerdown", (e) => show(toSlot(e), e.clientX, c.getBoundingClientRect().top + 30));
  c.addEventListener("pointerleave", hide); c.addEventListener("blur", hide);
  c.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const b = c.getBoundingClientRect();
    show(at + step, b.left + (X(Math.min(to - 1, Math.max(from, at + step))) / W) * b.width, b.top + 30);
  });

  const legend = el("div", { className: "legend" });
  const item = (t, color, cls = "") => { const n = el("span", { textContent: t, className: cls }); n.style.setProperty("--c", color); legend.append(n); };
  if (q.actual) item("Posted today", "var(--actual)");
  item("Forecast", "var(--forecast)"); item("Likely range", "var(--forecast)", "band");
  if (similar.some((x) => x.waits.length)) item("Similar past days", "var(--context)");

  const table = el("table", {}, el("thead", {}, el("tr", {}, ...["Time", "Wait", "Likely range"].map((t) => el("th", { textContent: t, scope: "col" })))),
    el("tbody", {}, ...Array.from({ length: to - from }, (_, k) => from + k).map((s) => {
      const done = q.actual && s <= state.live.now;
      return el("tr", {}, el("td", { textContent: slotText(s) }), el("td", { textContent: done ? `${q.actual[s] ?? "–"} posted` : shown(q.forecast[s]) }),
        el("td", { textContent: done || q.forecast[s] === null ? "" : `${shown(q.low[s])} to ${shown(q.high[s])}` }));
    })));
  const names = d.similar.map((x) => dayText(x, { weekday: "short", day: "numeric", month: "short" })).join(", ");
  box.append(legend, c, el("p", { className: "context", textContent: `Similar past days: ${names}.` }),
    el("details", {}, el("summary", { textContent: "Every 15 minutes as a table" }), table));
  requestAnimationFrame(draw);
  new ResizeObserver(draw).observe(box);
  return box;
}

/* ---------- past days tab ---------- */

function renderPast() {
  const date = $("pastday").value, p = state.past.days[date];
  if (!p) return;
  const [y, mo, da] = date.split("-");
  $("pastinfo").replaceChildren(`${p.holiday ?? "Ordinary day"}. Open ${slotText(p.hours[0])} to ${slotText(p.hours[1])}. Source: `,
    el("a", { href: `https://queue-times.com/parks/4/calendar/${y}/${mo}/${da}`, textContent: "Queue-Times, Disneyland Park" }), ", ",
    el("a", { href: `https://queue-times.com/parks/28/calendar/${y}/${mo}/${da}`, textContent: "Adventure World" }), ", collected by ",
    el("a", { href: "https://github.com/danishdynamite/disneyland-paris-wait-times", textContent: "this public archive" }), ".");
  const hours = Array.from({ length: 14 }, (_, h) => h).filter((h) => p.waits.some((r) => r[h] !== null && r[h] !== undefined));
  $("pasttable").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", { textContent: "Ride", scope: "col" }), ...hours.map((h) => el("th", { textContent: hourFormat.format(new Date((state.past.start_hour + h) * 3600000)), scope: "col" })))),
    el("tbody", {}, ...state.data.rides.map((r, i) => [r, p.waits[i]]).filter(([, w]) => w.some((v) => v !== null)).map(([r, w]) =>
      el("tr", {}, el("th", { textContent: r.name, scope: "row" }), ...hours.map((h) => {
        const v = w[h] ?? null, td = el("td", { textContent: v === null ? "" : Math.round(v) });
        if (v !== null) { td.style.background = `var(--h${heat(v)})`; td.style.color = `var(--t${heat(v)})`; }
        return td;
      })))));
}

/* ---------- accuracy tab ---------- */

function renderAbout() {
  const a = state.data.accuracy, d = (x) => dayText(x, { day: "numeric", month: "long", year: "numeric" });
  const table = (rows) => el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...["Forecast made", "Simple average", "This site (ML)", "Within 10 min"].map((t) => el("th", { textContent: t, scope: "col" })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, el("td", { textContent: r.when }), el("td", { textContent: `${r.simple.miss.toFixed(1)} min` }), el("td", {}, el("strong", { textContent: `${r.ml.miss.toFixed(1)} min` })), el("td", { textContent: `${r.ml.within10}%` }))))));
  const kinds = [...new Set(a.plan.map((r) => r.days))], link = (href, textContent) => el("a", { href, textContent });
  $("about").replaceChildren(
    el("h2", { textContent: "How far off is it?" }),
    el("p", { className: "context", textContent: `Average miss in minutes, for 15-minute slots where a wait of 20 minutes or more was forecast. Tested on ${d(a.from)} to ${d(a.to)}, always on days the model had not seen.` }),
    ...kinds.flatMap((k) => [el("h3", { textContent: k }), table([...a.plan, ...a.live].filter((r) => r.days === k))]),
    el("p", { className: "context", textContent: `The likely range held the real wait ${a.range_covers}% of the time.` }),
    el("h2", { textContent: "How it works" }),
    el("ul", {},
      el("li", { textContent: "Before the day: a model trained on every ride and quarter hour since August, using the time since opening, weekday, school holidays and the most recent comparable days." }),
      el("li", { textContent: "On the day: your phone fetches the posted waits every minute while the page is open, and a second model corrects the rest of the day." })),
    el("h2", { textContent: "What to keep in mind" }),
    el("ul", {},
      el("li", { textContent: `The past data starts in August 2026, so the model has not seen a January, spring or early summer day. Data used up to ${d(state.data.data_to)}.` }),
      el("li", { textContent: "These are the waits the parks post, not measured queue times." }),
      el("li", { textContent: "Weather did not improve accuracy in testing, so it is shown but not used." }),
      el("li", { textContent: "Breakdowns cannot be forecast." })),
    el("h2", { textContent: "Sources" }),
    el("ul", {},
      el("li", {}, "Past waits: ", link("https://queue-times.com/", "Queue-Times.com"), ", through ", link("https://github.com/danishdynamite/disneyland-paris-wait-times", "this public archive")),
      el("li", {}, "Live waits, today so far and opening hours: ", link("https://themeparks.wiki", "ThemeParks.wiki")),
      el("li", {}, "French school holidays: ", link("https://www.education.gouv.fr/calendrier-scolaire-100148", "Ministry of Education")),
      el("li", {}, "Planned closures: ", link("https://dlptips.com/planning-tips/dlp-closures-refurbs/", "DLP Tips")),
      el("li", {}, "Weather: ", link("https://open-meteo.com/", "Open-Meteo"))));
}

/* ---------- start ---------- */

function showTab(name) {
  for (const b of document.querySelectorAll("[data-tab]")) b.ariaPressed = String(b.dataset.tab === name);
  for (const s of ["plan", "past", "about"]) $(s).hidden = s !== name;
  if (name === "plan") renderPlan();
  scrollTo(0, 0);
}

async function start() {
  try {
    [state.data, state.past, state.trees] = await Promise.all(["forecast", "past", "live-model"].map((n) => getJSON(new URL(`data/${n}.json`, import.meta.url).href)));
  } catch (e) { $("status").textContent = "Could not load the forecast. Check your connection and reload."; return; }
  const { data } = state;
  data.parks.forEach((p, i) => $("park").append(el("option", { value: i, textContent: p.name })));
  $("scale").append(...Array.from({ length: 7 }, (_, i) => { const n = el("span"); n.style.background = `var(--h${i})`; return n; }));
  $("pastday").append(...Object.entries(state.past.days).reverse().map(([x, p]) => el("option", { value: x, textContent: `${dayText(x, { weekday: "long", day: "numeric", month: "long" })}${p.holiday ? ` (${p.holiday})` : ""}` })));
  document.querySelectorAll("[data-tab]").forEach((b) => { b.onclick = () => showTab(b.dataset.tab); });
  $("slider").oninput = (e) => chooseSlot(+e.target.value);
  $("earlier").onclick = () => chooseSlot(state.slot - 1);
  $("later").onclick = () => chooseSlot(state.slot + 1);
  $("now").onclick = () => chooseSlot(state.live.now, true);
  $("park").onchange = $("sort").onchange = renderPlan;
  $("pastday").onchange = renderPast;

  const { date, minutes } = F.parisNow();
  const asked = data.days.findIndex((d) => d.date === new URLSearchParams(location.search).get("day") && d.date >= date);
  let i = data.days.findIndex((d) => d.date === date);
  if (i >= 0 && F.slotOf(minutes) >= Math.max(data.days[i].hours[0][1], data.days[i].hours[1][1]) && data.days[i + 1]) i++;
  if (i < 0 && date > data.days.at(-1).date) { $("status").textContent = "This forecast has run out and needs rebuilding."; i = data.days.length - 1; }
  chooseDay(asked >= 0 ? asked : Math.max(0, i));
  showStatus(); renderPast(); renderAbout();
  await refreshLive();
  setInterval(() => { if (!document.hidden) refreshLive(); }, 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshLive(); });
}
start();
