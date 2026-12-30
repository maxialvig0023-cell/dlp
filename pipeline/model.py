"""Plan model (days ahead) and live model (rest of today)."""
from datetime import date

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from data import NSLOT, Data, days_since_holiday, holiday_name

PLAN_FEATURES = ["ride", "slot", "dow", "weekend", "holiday", "since_holiday", "since_open", "to_close", "lead",
                 "base", "base_recent", "base_all", "base_dow", "base_day", "trend"]
LIVE_FEATURES = ["plan", "slot", "ahead", "since_open", "to_close", "last", "last_gap", "hour_gap", "ride_ratio",
                 "park_ratio", "park_gap", "holiday", "weekend", "plan_day", "scaled"]


def regressor(**kw):
    p = dict(loss="absolute_error", max_iter=300, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=250,
             l2_regularization=1.0, early_stopping=False, random_state=0)
    return HistGradientBoostingRegressor(**{**p, **kw})


def _mean(a, axis):
    n = np.sum(~np.isnan(a), axis=axis)
    return np.where(n > 0, np.nansum(a, axis=axis) / np.maximum(n, 1), np.nan)


def smooth(a):
    p = np.pad(a, [(0, 0)] * (a.ndim - 1) + [(1, 1)], constant_values=np.nan)
    out = _mean(np.stack([p[..., :-2], p[..., 1:-1], p[..., 1:-1], p[..., 2:]]), 0)
    return np.where(np.isnan(a), np.nan, out)


class Averages:
    """Averages over comparable past days. Only ever looks at days up to `origin`."""

    def __init__(self, data: Data):
        self.d = data
        self.we = np.array([x.weekday() >= 5 for x in data.days])
        self.dow = np.array([x.weekday() for x in data.days])
        self.hol = np.array([holiday_name(x) is not None for x in data.days])
        self.usable = ~np.isnan(data.W).all((0, 2))      # days not dropped for a frozen feed
        self.open = np.array([[self.hours(p, x)[0] for x in data.days] for p in range(2)])

    def hours(self, park: int, day: date):
        return self.d.hours.get((park, day.isoformat()), (4, NSLOT - 4))

    def comparable(self, day: date, origin: int, limit: int = 15) -> np.ndarray:
        """Past days of the same kind: same holiday status and same part of the week."""
        a = np.arange(max(0, origin - 69), origin + 1)
        a = a[self.usable[a]]
        hol, we = holiday_name(day) is not None, day.weekday() >= 5
        for pick in (a[(self.hol[a] == hol) & (self.we[a] == we)], a[self.hol[a] == hol], a[self.we[a] == we], a):
            if len(pick) >= 3:
                return pick[-limit:]
        return a

    def mean(self, day: date, chosen) -> np.ndarray:
        """[ride, slot] average of the chosen days by clock time, within `day`'s opening hours.

        Lining mornings up on opening time instead was tested and was less accurate.
        """
        out = _mean(self.d.W[:, chosen], 1)
        for p in range(2):
            o, c = self.hours(p, day)
            out[self.d.park == p, :max(0, o - 4)] = np.nan
            out[self.d.park == p, c:] = np.nan
        return smooth(out)


def plan_features(avg: Averages, day: date, origin: int):
    """Feature cube [ride, slot, feature] for one day, using days up to index `origin` only."""
    d = avg.d
    n = len(d.rides)
    chosen = avg.comparable(day, origin)
    base = avg.mean(day, chosen)
    recent = avg.mean(day, chosen[-8:])
    last14 = np.arange(max(0, origin - 13), origin + 1)
    same = np.arange(max(0, origin - 69), origin + 1)
    same = same[(avg.dow[same] == day.weekday()) & (avg.hol[same] == (holiday_name(day) is not None))]
    X = np.empty((n, NSLOT, len(PLAN_FEATURES)))
    X[..., 0] = np.arange(n)[:, None]
    X[..., 1] = np.arange(NSLOT)
    X[..., 2:6] = [day.weekday(), day.weekday() >= 5, holiday_name(day) is not None, min(days_since_holiday(day), 60)]
    o = np.array([avg.hours(p, day) for p in range(2)])[d.park]
    X[..., 6] = np.arange(NSLOT) - o[:, :1]
    X[..., 7] = o[:, 1:] - np.arange(NSLOT)
    X[..., 8] = (day - d.days[origin]).days
    X[..., 9], X[..., 10] = base, recent
    X[..., 11] = avg.mean(day, last14)
    X[..., 12] = avg.mean(day, same[-6:]) if len(same) else np.nan
    X[..., 13] = _mean(base, 1)[:, None]
    X[..., 14] = np.nansum(recent) / max(1.0, np.nansum(np.where(np.isnan(recent), np.nan, base)))
    return X


def fit_plan(avg: Averages, last: int, leads=(1, 3, 6, 9, 13), seed=0, first: int = 10, **kw):
    """Train on days up to index `last`; each day is seen at two random distances ahead."""
    rng = np.random.default_rng(seed)
    Xs, ys = [], []
    for j in range(first, last + 1):
        for lead in rng.choice(leads, 2, replace=False):
            if j - lead < 6:
                continue
            X = plan_features(avg, avg.d.days[j], j - lead)
            ok = ~np.isnan(avg.d.W[:, j]) & ~np.isnan(X[..., 9])
            Xs.append(X[ok])
            ys.append(avg.d.W[:, j][ok] - X[..., 9][ok])
    return regressor(random_state=seed, categorical_features=[0], **kw).fit(np.concatenate(Xs), np.concatenate(ys))


def forecast_day(model, avg: Averages, day: date, origin: int):
    """(simple average, ML forecast), each [ride, slot]."""
    X = plan_features(avg, day, origin)
    base = X[..., 9]
    out = np.full(base.shape, np.nan)
    ok = ~np.isnan(base)
    out[ok] = np.maximum(0, base[ok] + model.predict(X[ok]))
    return base, out


def live_features(plan, seen, now: int, park, hours, holiday: bool, weekend: bool):
    """Feature cube [ride, slot, feature] at slot `now`. `seen` holds today's waits, NaN if closed.

    docs/forecast.js has the same function; tests compare the two.
    """
    n = len(plan)
    o = np.array([hours[p] for p in park])
    slots = np.arange(NSLOT)
    past = (slots <= now) & (slots >= o[:, :1]) & ~np.isnan(seen) & ~np.isnan(plan)
    s, p = np.where(past, seen, 0.0), np.where(past, plan, 0.0)
    hour = past & (slots > now - 4)
    gap_n = hour.sum(1)
    hour_gap = np.where(gap_n > 0, ((s - p) * hour).sum(1) / np.maximum(gap_n, 1), np.nan)
    ride_ratio = (s.sum(1) + 60) / (p.sum(1) + 60)
    park_ratio, park_gap = np.ones(n), np.zeros(n)
    for k in set(park.tolist()):
        m = park == k
        park_ratio[m] = np.clip((s[m].sum() + 100) / (p[m].sum() + 100), 0.4, 2.5)
        park_gap[m] = ((s - p) * hour)[m].sum() / max(1, hour[m].sum())
    X = np.empty((n, NSLOT, len(LIVE_FEATURES)))
    X[..., 0] = plan
    X[..., 1] = slots
    X[..., 2] = slots - now
    X[..., 3] = slots - o[:, :1]
    X[..., 4] = o[:, 1:] - slots
    X[..., 5] = np.where(past[:, now], seen[:, now], np.nan)[:, None]
    X[..., 6] = np.where(past[:, now], seen[:, now] - plan[:, now], np.nan)[:, None]
    X[..., 7] = hour_gap[:, None]
    X[..., 8] = ride_ratio[:, None]
    X[..., 9] = park_ratio[:, None]
    X[..., 10] = park_gap[:, None]
    X[..., 11], X[..., 12] = holiday, weekend
    X[..., 13] = _mean(plan, 1)[:, None]
    X[..., 14] = plan * park_ratio[:, None]
    return X


def live_rows(avg: Averages, plan, j: int, share: float, rng):
    """Training rows for day `j`: many moments of the day, each looking at the slots still to come."""
    d, day = avg.d, avg.d.days[j]
    hours = {p: avg.hours(p, day) for p in range(2)}
    seen = d.W[:, j]
    Xs, ys = [], []
    for now in range(hours[0][0], hours[0][1] - 1):
        X = live_features(plan[:, j], seen, now, d.park, hours, bool(avg.hol[j]), bool(avg.we[j]))
        ok = ~np.isnan(seen) & ~np.isnan(X[..., 0]) & (np.arange(NSLOT) > now)
        if share < 1:
            ok &= rng.random(ok.shape) < share
        Xs.append(X[ok])
        ys.append(seen[ok])
    return np.concatenate(Xs), np.concatenate(ys)


def fit_live(avg: Averages, plan, last: int, first: int = 28, share: float = 0.2, seed: int = 0, **kw):
    """Learn how far to move from `plan * park_ratio`, from plans made before each day."""
    rng = np.random.default_rng(seed)
    rows = [live_rows(avg, plan, j, share, rng) for j in range(first, last + 1)]
    X, y = np.concatenate([r[0] for r in rows]), np.concatenate([r[1] for r in rows])
    return regressor(random_state=seed, max_leaf_nodes=24, max_iter=200, learning_rate=0.06, **kw).fit(X, y - X[:, -1])


def export_trees(model) -> dict:
    """Flatten a fitted model so the browser can score it."""
    out = {"baseline": float(model._baseline_prediction.ravel()[0]), "roots": [], "f": [], "t": [], "l": [], "r": [],
           "m": [], "v": []}
    for (tree,) in model._predictors:
        start = len(out["f"])
        out["roots"].append(start)
        for q in tree.nodes:
            leaf = bool(q["is_leaf"])
            out["f"].append(-1 if leaf else int(q["feature_idx"]))
            out["t"].append(0 if leaf else min(float(q["num_threshold"]), 1e300))  # exact, and no infinity: JSON has none
            out["l"].append(0 if leaf else start + int(q["left"]))
            out["r"].append(0 if leaf else start + int(q["right"]))
            out["m"].append(int(q["missing_go_to_left"]))
            out["v"].append(round(float(q["value"]), 5) if leaf else 0)
    return out


def score_trees(t: dict, x) -> float:
    total = t["baseline"]
    for i in t["roots"]:
        while t["f"][i] >= 0:
            v = x[t["f"][i]]
            left = t["m"][i] if np.isnan(v) else v <= t["t"][i]
            i = t["l"][i] if left else t["r"][i]
        total += t["v"][i]
    return total
