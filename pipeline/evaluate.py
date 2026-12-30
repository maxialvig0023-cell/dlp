"""Rolling test: forecast past days using only what was known before them."""
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent.parent
WORKERS = max(1, (os.cpu_count() or 4) // 2 - 1)

import numpy as np  # noqa: E402

import data as D  # noqa: E402
import model as M  # noqa: E402

FIRST_TEST = date(2026, 10, 10)
_avg = None


def averages():
    global _avg
    if _avg is None:
        _avg = M.Averages(D.load(ROOT / "data" / "waits.csv", D.load_hours(ROOT / "data")))
    return _avg


def _plan_block(args):
    start, stop, lead, kw = args
    avg = averages()
    model = M.fit_plan(avg, start - lead, **kw)
    return start, stop, [M.forecast_day(model, avg, avg.d.days[j], j - lead) for j in range(start, stop)]


def rolling_plan(lead: int = 6, first: int = 28, step: int = 7, **kw):
    """(simple average, ML) as [ride, day, slot]; every day forecast `lead` days ahead by a model that never saw it."""
    avg = averages()
    shape = avg.d.W.shape
    base, ml = np.full(shape, np.nan), np.full(shape, np.nan)
    jobs = [(a, min(a + step, shape[1]), lead, kw) for a in range(first, shape[1], step)]
    with ProcessPoolExecutor(WORKERS) as ex:
        for a, b, out in ex.map(_plan_block, jobs):
            for j, (x, y) in zip(range(a, b), out):
                base[:, j], ml[:, j] = x, y
    return base, ml


def score(pred, avg, rides=None, days=None, lo=0, hi=D.NSLOT):
    W = avg.d.W
    ok = ~np.isnan(W) & ~np.isnan(pred)
    ok[:, :avg.d.days.index(FIRST_TEST)] = False
    if days is not None:
        ok &= days[None, :, None]
    if rides is not None:
        ok[rides:] = False
    ok[:, :, :lo] = False
    ok[:, :, hi:] = False
    e = pred[ok] - W[ok]
    return {"miss": round(float(np.abs(e).mean()), 2), "bias": round(float(e.mean()), 2),
            "within10": round(100 * float((np.abs(e) <= 10).mean())), "n": int(ok.sum())}


def _live_block(args):
    start, stop, plan = args
    avg = averages()
    model = M.fit_live(avg, plan, start - 1)
    rng = np.random.default_rng(0)
    out = []
    for j in range(start, stop):
        X, y = M.live_rows(avg, plan, j, 1.0, rng)
        if not len(y):
            continue                    # day dropped for a frozen feed
        out.append(np.column_stack([np.full(len(y), j), X[:, [0, 1, 2, 5, 14]], np.maximum(0, X[:, 14] + model.predict(X)), y]))
    return np.concatenate(out)


LIVE_COLUMNS = ["day", "plan", "slot", "ahead", "last", "scaled", "ml", "actual"]


def rolling_live(plan, step: int = 21):
    """One row per (moment of the day, slot still to come) on test days, from models trained on earlier days only."""
    avg = averages()
    a0, m = avg.d.days.index(FIRST_TEST), len(avg.d.days)
    jobs = [(a, min(a + step, m), plan) for a in range(a0, m, step)]
    with ProcessPoolExecutor(WORKERS) as ex:
        return np.concatenate(list(ex.map(_live_block, jobs)))


def _final_plan(args):
    return M.fit_plan(averages(), args[0], seed=args[1])


def _final_live(args):
    return M.fit_live(averages(), args[1], args[0])


def final_models(plan, last: int, seeds: int = 3):
    """(plan models, live model) trained on every complete day."""
    with ProcessPoolExecutor(WORKERS) as ex:
        plans = [ex.submit(_final_plan, (last, s)) for s in range(seeds)]
        live = ex.submit(_final_live, (last, plan))
        return [p.result() for p in plans], live.result()


if __name__ == "__main__":
    sys.exit("run build.py")
