"""Train on everything known so far and write the site's data files to docs/data/."""
import json
import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault("OMP_NUM_THREADS", "2")

import numpy as np  # noqa: E402

import data as D  # noqa: E402
import evaluate as E  # noqa: E402
import model as M  # noqa: E402

ROOT = Path(__file__).parent.parent
OUT = ROOT / "docs" / "data"
HORIZON = 15
LEVELS = [0, 10, 20, 30, 45, 60, 999]     # bins of forecast wait, for the likely range
AHEAD = [0, 2, 4, 8, 16, 99]              # bins of slots ahead, for the live range
BUSY = 20                                 # accuracy is quoted where a wait of 20+ minutes was forecast


def key(name):
    s = unicodedata.normalize("NFKD", name.replace("’", "'")).encode("ascii", "ignore").decode().lower()
    return re.sub("[^a-z0-9]", "", s)


def label(name):
    return re.sub(r"(, presented by.*|[®™*])", "", name).replace(" : ", ": ").strip()


def clean(a, digits=1):
    return [[None if np.isnan(v) else round(float(v), digits) for v in row] for row in a]


def range_table(pred, err, ahead=None):
    """10th and 90th percentile of (actual - forecast) for each bin."""
    lv = np.clip(np.digitize(pred, LEVELS) - 1, 0, len(LEVELS) - 2)
    ah = np.zeros(len(pred), int) if ahead is None else np.clip(np.digitize(ahead, AHEAD, right=True) - 1, 0, len(AHEAD) - 2)
    table = []
    for a in range(ah.max() + 1):
        table.append([[round(float(q), 1) for q in np.quantile(err[(lv == i) & (ah == a)], [0.1, 0.9])]
                      if ((lv == i) & (ah == a)).sum() > 50 else [-20.0, 20.0] for i in range(len(LEVELS) - 1)])
    return table


def add_range(pred, table):
    lv = np.clip(np.digitize(np.nan_to_num(pred), LEVELS) - 1, 0, len(LEVELS) - 2)
    t = np.array(table[0])
    return np.maximum(0, pred + t[lv, 0]), pred + t[lv, 1]


def stats(pred, actual):
    e = pred - actual
    return {"miss": round(float(np.abs(e).mean()), 1), "within10": round(100 * float((np.abs(e) <= 10).mean()))}


def usually_open(avg, day, chosen):
    """Share of comparable days a ride was running this long after the park opened (or, later on, at this time)."""
    W = avg.d.W[:, chosen]
    ran = np.maximum(1, (~np.isnan(W)).any(2).sum(1))[:, None]
    out = (~np.isnan(W)).sum(1) / ran
    for p in range(2):
        o, _ = avg.hours(p, day)
        rows = np.flatnonzero(avg.d.park == p)
        for s in range(max(0, o - 4), o + 10):
            at = s - o + avg.open[p, chosen]
            ok = at >= 0
            seen = ~np.isnan(W[rows][:, np.flatnonzero(ok), at[ok]])
            out[rows, s] = seen.sum(1) / ran[rows, 0]
    return out


def similar_days(avg, day, count=5):
    """Past days most like `day`: weekday, holiday status, opening hours, just after a holiday, recent."""
    want = (day.weekday(), D.holiday_name(day) is not None, avg.hours(0, day), D.days_since_holiday(day) <= 7)
    scored = []
    for j, x in enumerate(avg.d.days):
        if (~np.isnan(avg.d.W[:, j])).sum() < 300:
            continue
        got = (x.weekday(), D.holiday_name(x) is not None, avg.hours(0, x), D.days_since_holiday(x) <= 7)
        same = 4 * (got[1] == want[1]) + 3 * (got[0] == want[0]) + 2 * (got[2] == want[2]) + 2 * (got[3] and want[3])
        scored.append((same + 4 * j / len(avg.d.days), x))
    return [x for _, x in sorted(scored, reverse=True)[:count]]


def main():
    today = datetime.now(ZoneInfo("Europe/Paris")).date()
    avg = E.averages()
    d = avg.d
    last = len(d.days) - 1
    while d.days[last] >= today:            # today is incomplete: never train on it
        last -= 1
    base, oof = E.rolling_plan(6)
    rows = E.rolling_live(oof)
    c = {n: rows[:, i] for i, n in enumerate(E.LIVE_COLUMNS)}

    first = d.days.index(E.FIRST_TEST)
    ok = ~np.isnan(d.W) & ~np.isnan(oof)
    ok[:, :first] = ok[:, last + 1:] = False
    err = d.W[ok] - oof[ok]
    plan_table = range_table(oof[ok], err)
    lo, hi = add_range(oof, plan_table)
    live_table = range_table(c["ml"], c["actual"] - c["ml"], c["ahead"])

    accuracy = {"from": E.FIRST_TEST.isoformat(), "to": d.days[last].isoformat(), "plan": [], "live": [],
                "range_covers": round(100 * float(((d.W >= lo) & (d.W <= hi))[ok].mean()))}
    clock = np.broadcast_to(np.arange(D.NSLOT) - avg.open[d.park][:, :, None], d.W.shape)
    for name, hol in (("Ordinary days", False), ("School holidays", True)):
        k = ok & (avg.hol == hol)[None, :, None] & (oof >= BUSY)
        accuracy["plan"].append({"days": name, "when": "6 days before", "simple": stats(base[k], d.W[k]), "ml": stats(oof[k], d.W[k])})
        q = k & (clock >= 0) & (clock < 6)
        accuracy["plan"].append({"days": name, "when": "6 days before, first 90 minutes", "simple": stats(base[q], d.W[q]), "ml": stats(oof[q], d.W[q])})
        z = (avg.hol[c["day"].astype(int)] == hol) & (c["plan"] >= BUSY)
        for when, w in (("live, next hour", c["ahead"] <= 4), ("live, 1 to 3 hours ahead", (c["ahead"] > 4) & (c["ahead"] <= 12))):
            accuracy["live"].append({"days": name, "when": when, "simple": stats(c["scaled"][z & w], c["actual"][z & w]),
                                     "ml": stats(c["ml"][z & w], c["actual"][z & w])})

    plans, live = E.final_models(oof, last)

    ids, parks = {}, D.CONFIG["parks"]
    for i in range(len(parks)):
        for x in json.loads((ROOT / "data" / f"live_{i}.json").read_text())["liveData"]:
            ids[key(x["name"])] = x["id"]
    seen_lately = ~np.isnan(d.W[:, max(0, last - 20):last + 1]).all((1, 2))
    show = [r for r in range(len(d.rides)) if key(d.rides[r]) in ids]

    days, wanted = [], set()
    for i in range(HORIZON):
        day = today + timedelta(i)
        out = np.mean([M.forecast_day(m, avg, day, last)[1] for m in plans], 0)
        out[usually_open(avg, day, avg.comparable(day, last)) < 0.5] = np.nan
        a, b = add_range(out, plan_table)
        closed = {}
        for n, r in enumerate(show):
            for x in D.CONFIG["closures"]:
                if x["ride"] == d.rides[r] and x["from"] <= day.isoformat() <= (x["to"] or "9999"):
                    closed[n] = x["source"]
            if not seen_lately[r]:
                closed.setdefault(n, None)
        other = [{"name": x["ride"], "source": x["source"]} for x in D.CONFIG["closures"]
                 if x["ride"] not in d.rides and x["from"] <= day.isoformat() <= (x["to"] or "9999")]
        like = similar_days(avg, day)
        wanted |= set(like)
        days.append({"date": day.isoformat(), "holiday": D.holiday_name(day), "since_holiday": D.days_since_holiday(day),
                     "weekend": day.weekday() >= 5, "hours": [avg.hours(p, day) for p in range(2)],
                     "hours_known": all((p, day.isoformat()) in d.hours for p in range(2)),
                     "plan": clean(out[show]), "low": clean(a[show], 0), "high": clean(b[show], 0),
                     "closed": closed, "closed_other": other, "similar": [x.isoformat() for x in like]})

    past = {}
    for x in sorted(wanted):                # hourly averages only: see design/design.md, "Data"
        w = d.W[show][:, d.days.index(x)]
        pad = np.concatenate([np.full((len(show), 2), np.nan), w], 1)     # 08:00 start
        hourly = M._mean(pad.reshape(len(show), -1, 4), 2)
        past[x.isoformat()] = {"holiday": D.holiday_name(x), "hours": avg.hours(0, x), "waits": clean(hourly, 0)}

    OUT.mkdir(parents=True, exist_ok=True)

    def save(name, obj):
        (OUT / name).write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
        print(name, (OUT / name).stat().st_size // 1024, "KB")

    save("forecast.json", {
        "built": datetime.now(ZoneInfo("Europe/Paris")).isoformat(timespec="minutes"), "data_to": d.days[last].isoformat(),
        "slots": {"start": D.SLOT0, "step": D.STEP, "count": D.NSLOT}, "parks": parks,
        "rides": [{"name": label(d.rides[r]), "id": ids[key(d.rides[r])], "park": int(d.park[r])} for r in show],
        "days": days, "accuracy": accuracy, "range": {"levels": LEVELS, "ahead": AHEAD, "table": live_table}})
    save("past.json", {"start_hour": 8, "days": past})
    save("live-model.json", M.export_trees(live))
    print(json.dumps(accuracy, indent=1))


if __name__ == "__main__":
    main()
