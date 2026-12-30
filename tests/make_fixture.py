"""Write tests/fixture.json: Python's live forecast on made-up data, for the browser code to match."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent / "pipeline"))
import model as M  # noqa: E402

rng = np.random.default_rng(3)
park = np.array([0, 0, 0, 1, 1, 1])
hours = {0: (4, 50), 1: (4, 48)}
N = M.NSLOT


def day():
    plan = np.round(rng.uniform(5, 80, (6, 1)) + 10 * np.sin(np.arange(N) / 9) + 10, 1)
    plan[:, 50:] = np.nan
    plan[2, :8] = np.nan
    seen = np.maximum(0, 5 * np.round((plan * rng.uniform(0.6, 1.6) + rng.normal(0, 8, plan.shape)) / 5))
    seen[1, 15:22] = np.nan                  # a breakdown
    return plan, seen


X, y = [], []
for _ in range(60):
    p, s = day()
    now = int(rng.integers(5, 44))
    f = M.live_features(p, s, now, park, hours, False, False)
    ok = ~np.isnan(p) & ~np.isnan(s) & (np.arange(N) > now)
    X.append(f[ok])
    y.append(s[ok] - f[ok][:, -1])
model = M.regressor(max_iter=40).fit(np.concatenate(X), np.concatenate(y))
cases = []
for now in (2, 4, 9, 18, 30, 47):
    p, s = day()
    s[:, now + 1:] = np.nan
    f = M.live_features(p, s, now, park, hours, now == 9, now == 18)
    want = np.full(p.shape, np.nan)
    ok = ~np.isnan(p) & (np.arange(N) > now)
    want[ok] = np.maximum(0, f[ok][:, -1] + model.predict(f[ok]))
    cases.append({"now": now, "holiday": now == 9, "weekend": now == 18, **{
        k: [[None if np.isnan(v) else round(float(v), 6) for v in r] for r in a] for k, a in (("plan", p), ("seen", s), ("want", want))}})
Path(__file__).with_name("fixture.json").write_text(json.dumps(
    {"park": park.tolist(), "hours": [hours[0], hours[1]], "trees": M.export_trees(model), "cases": cases}, separators=(",", ":")))
