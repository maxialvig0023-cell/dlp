// Forecast logic for the page. No DOM here, so Node can test it.
export const SLOT0 = 510, STEP = 15, NSLOT = 54;

const PARIS = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Paris", hourCycle: "h23",
  year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
});

/** Paris date and minutes since midnight, whatever zone the device is in. */
export function parisNow(when = new Date()) {
  const p = Object.fromEntries(PARIS.formatToParts(when).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, minutes: +p.hour * 60 + +p.minute };
}

export const slotOf = (minutes) => Math.floor((minutes - SLOT0) / STEP);

/** Epoch milliseconds at which a slot starts on a Paris date. */
export function slotEpoch(date, slot) {
  const noon = Date.parse(`${date}T12:00:00Z`);
  const offset = parisNow(new Date(noon)).minutes - 720;
  return Date.parse(`${date}T00:00:00Z`) + (SLOT0 + slot * STEP - offset) * 60000;
}

const waitOf = (x) => (x.status === "OPERATING" ? x.queue?.STANDBY?.waitTime ?? null : null);

/** Today's waits at each slot start, [ride][slot], from ThemeParks.wiki park history. */
export function seenFromHistory(histories, rides, date, now) {
  const byId = new Map();
  for (const h of histories) for (const e of h?.entities ?? []) byId.set(e.id, e);
  const starts = Array.from({ length: NSLOT }, (_, s) => slotEpoch(date, s));
  return rides.map((r) => {
    const out = Array(NSLOT).fill(null);
    const e = byId.get(r.id);
    if (!e) return out;
    const events = (e.history ?? []).map((x) => [Date.parse(x.time), waitOf(x)]).sort((a, b) => a[0] - b[0]);
    let i = 0, value = e.opening ? waitOf(e.opening) : null;
    for (let s = 0; s <= Math.min(now, NSLOT - 1); s++) {
      while (i < events.length && events[i][0] <= starts[s]) value = events[i++][1];
      out[s] = value;
    }
    return out;
  });
}

/** Current state of each ride from the live feed. */
export function liveNow(feeds, rides) {
  const byId = new Map();
  for (const f of feeds) for (const x of f?.liveData ?? []) byId.set(x.id, x);
  return rides.map((r) => {
    const x = byId.get(r.id);
    return x ? { status: x.status, wait: waitOf(x) } : { status: "UNKNOWN", wait: null };
  });
}

const mean = (a) => {
  const v = a.filter((x) => x !== null);
  return v.length ? v.reduce((s, x) => s + x, 0) / v.length : NaN;
};

/** Same features as live_features() in pipeline/model.py. Returns [ride][slot] arrays for slots after `now`. */
export function liveFeatures(plan, seen, now, park, hours, holiday, weekend) {
  const parks = new Map();
  const rides = plan.map((p, r) => {
    const open = hours[park[r]][0];
    let s = 0, q = 0, gap = 0, n = 0;
    for (let i = Math.max(0, open); i <= Math.min(now, NSLOT - 1); i++) {
      if (seen[r][i] === null || p[i] === null) continue;
      s += seen[r][i]; q += p[i];
      if (i > now - 4) { gap += seen[r][i] - p[i]; n++; }
    }
    const k = parks.get(park[r]) ?? { s: 0, q: 0, gap: 0, n: 0 };
    k.s += s; k.q += q; k.gap += gap; k.n += n;
    parks.set(park[r], k);
    const has = now >= open && now < NSLOT && seen[r][now] !== null && p[now] !== null;
    return { last: has ? seen[r][now] : NaN, lastGap: has ? seen[r][now] - p[now] : NaN,
      hourGap: n ? gap / n : NaN, ratio: (s + 60) / (q + 60), day: mean(p) };
  });
  return plan.map((p, r) => {
    const [open, close] = hours[park[r]], a = rides[r], k = parks.get(park[r]);
    const ratio = Math.min(2.5, Math.max(0.4, (k.s + 100) / (k.q + 100)));
    const parkGap = k.gap / Math.max(1, k.n);
    return p.map((v, s) => (v === null || s <= now ? null : [v, s, s - now, s - open, close - s, a.last, a.lastGap,
      a.hourGap, a.ratio, ratio, parkGap, +holiday, +weekend, a.day, v * ratio]));
  });
}

export function scoreTrees(t, x) {
  let total = t.baseline;
  for (let i of t.roots) {
    while (t.f[i] >= 0) {
      const v = x[t.f[i]];
      i = (Number.isNaN(v) ? t.m[i] : v <= t.t[i]) ? t.l[i] : t.r[i];
    }
    total += t.v[i];
  }
  return total;
}

const bin = (edges, v, right) => {
  let i = 0;
  while (i < edges.length - 2 && (right ? v > edges[i + 1] : v >= edges[i + 1])) i++;
  return i;
};

/** Forecast for the rest of today: {value, low, high} as [ride][slot]; null up to `now` and when closed. */
export function reforecast(trees, range, plan, seen, now, park, hours, holiday, weekend) {
  const X = liveFeatures(plan, seen, now, park, hours, holiday, weekend);
  const value = X.map((row) => row.map((x) => (x ? Math.max(0, x[14] + scoreTrees(trees, x)) : null)));
  const edge = (side) => value.map((row, r) => row.map((v, s) => {
    if (v === null) return null;
    const t = range.table[bin(range.ahead, X[r][s][2], true)][bin(range.levels, v, false)];
    return Math.max(0, v + t[side]);
  }));
  return { value, low: edge(0), high: edge(1) };
}

/** Best hour left in the day: the four slots in a row with the lowest average wait. */
export function bestHour(row, from, to) {
  let best = null;
  for (let s = Math.max(0, from); s + 4 <= to; s++) {
    const w = row.slice(s, s + 4);
    if (w.some((v) => v === null)) continue;
    const m = (w[0] + w[1] + w[2] + w[3]) / 4;
    if (!best || m < best.wait - 0.5) best = { slot: s, wait: m };
  }
  return best;
}

export const round5 = (v) => Math.round(v / 5) * 5;
