import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent / "pipeline"))
import data as D  # noqa: E402
import model as M  # noqa: E402

HEAD = "date,time,park,attraction,status,standby_wait_minutes\n"


def fake(ndays=90, start=date(2026, 8, 21), rides=4):
    days = [start + timedelta(i) for i in range(ndays)]
    hours = {(p, (start + timedelta(i)).isoformat()): (4, 50) for p in range(2) for i in range(ndays + 20)}
    rng = np.random.default_rng(1)
    W = np.full((rides, ndays, D.NSLOT), np.nan)
    for j, x in enumerate(days):
        level = 60 if D.holiday_name(x) else 20
        W[:, j, 4:50] = level + rng.integers(0, 5, (rides, 46))
    return D.Data([f"r{i}" for i in range(rides)], np.array([0, 0, 1, 1]), days, W, hours)


def test_slots_are_exact_quarter_hours():
    assert D.slot_of("08:30") == 0 and D.slot_of("09:30") == 4 and D.time_of(4) == "09:30" and D.time_of(53) == "21:45"


def test_holidays():
    assert D.holiday_name(date(2027, 1, 3)) == "Christmas holidays"
    assert D.holiday_name(date(2027, 1, 5)) is None and D.days_since_holiday(date(2027, 1, 5)) == 2


def test_load_cleans_rows(tmp_path):
    rows = [f"2026-09-{d:02d},{t},Disneyland Park,{n},{s},{w}" for d in range(1, 21) for t in
            [D.time_of(i) for i in range(54)] for n, s, w in
            (("Fast\u200b Ride", "OPEN", 40 + 5 * (int(t[3:]) // 15 % 2)), ("Fast Ride Single Rider", "OPEN", 5), ("Shut", "CLOSED", 0))]
    f = tmp_path / "w.csv"
    f.write_text(HEAD + "\n".join(rows))
    got = D.load(f, {(0, "2026-09-01"): (4, 50)})
    assert got.rides == ["Fast Ride"]
    assert np.isnan(got.W[0, 0, 50:]).all() and got.W[0, 0, 4] == 40 and got.W[0, 0, 5] == 45


def test_ordinary_days_ignore_holiday_days():
    avg = M.Averages(fake())
    j = avg.d.days.index(date(2026, 11, 3))
    base = avg.mean(date(2026, 11, 3), avg.comparable(date(2026, 11, 3), j - 6))
    assert 19 < np.nanmean(base) < 26                # holiday days sit at 60


def test_dropped_days_are_not_counted_as_comparable():
    d = fake()
    d.W[:, 80:84] = np.nan
    chosen = M.Averages(d).comparable(d.days[-1] + timedelta(2), 89)
    assert not set(chosen) & {80, 81, 82, 83} and len(chosen) == 15


def test_features_never_use_days_after_origin():
    a, b = fake(), fake()
    b.W[:, 61:] = 999
    day = a.days[66]
    np.testing.assert_array_equal(M.plan_features(M.Averages(a), day, 60), M.plan_features(M.Averages(b), day, 60))


def test_average_keeps_clock_time_and_opening_hours():
    d = fake()
    d.W[:] = np.arange(D.NSLOT) * 1.0
    target = d.days[-1] + timedelta(3)
    for p in range(2):
        d.hours[p, target.isoformat()] = (6, 40)
    avg = M.Averages(d)
    got = avg.mean(target, avg.comparable(target, len(d.days) - 1))
    assert got[0, 20] == 20 and np.isnan(got[0, :2]).all() and np.isnan(got[0, 40:]).all()


def test_days_with_a_frozen_feed_are_dropped():
    rng = np.random.default_rng(0)
    W = rng.integers(4, 16, (6, 3, D.NSLOT)) * 5.0
    W[:, 1, 5:] = 55                                  # stuck from mid-morning
    W[0, 2, 10:20] = 40                               # one ride steady for a while is normal
    assert D.stuck_days(W).tolist() == [False, True, False]


def test_live_features_ignore_the_future():
    plan = np.full((4, D.NSLOT), 30.0)
    a = np.full((4, D.NSLOT), 45.0)
    b = a.copy()
    b[:, 21:] = 999
    args = (20, np.array([0, 0, 1, 1]), {0: (4, 50), 1: (4, 50)}, False, False)
    A, B = M.live_features(plan, a, *args), M.live_features(plan, b, *args)
    np.testing.assert_array_equal(A, B)
    assert 1.4 < A[0, 30, 9] < 1.5 and A[0, 30, 5] == 45


def test_exported_trees_match_sklearn():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(4000, 5))
    X[rng.random(X.shape) < 0.1] = np.nan
    m = M.regressor(max_iter=30).fit(X, np.nan_to_num(X[:, 0]) * 5 + np.nan_to_num(X[:, 1]))
    t = M.export_trees(m)
    np.testing.assert_allclose([M.score_trees(t, x) for x in X[:200]], m.predict(X[:200]), atol=2e-3)


def test_exported_trees_are_valid_json_when_only_missing_values_split():
    import json
    x = np.full((2000, 1), np.nan)
    x[:1000, 0] = 1.0
    m = M.regressor(max_iter=3).fit(x, np.r_[np.zeros(1000), np.ones(1000) * 9])
    t = json.loads(json.dumps(M.export_trees(m), allow_nan=False))
    np.testing.assert_allclose([M.score_trees(t, v) for v in x[[0, 1500]]], m.predict(x[[0, 1500]]), atol=1e-3)
