"""Load past waits and opening hours into arrays indexed [ride, day, slot]."""
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SLOT0, STEP, NSLOT = 510, 15, 54  # 08:30, 15 minutes, up to 21:45

CONFIG = json.loads((Path(__file__).parent / "config.json").read_text())


def slot_of(hhmm: str) -> int:
    return (int(hhmm[:2]) * 60 + int(hhmm[3:5]) - SLOT0) // STEP


def time_of(slot: int) -> str:
    m = SLOT0 + slot * STEP
    return f"{m // 60:02d}:{m % 60:02d}"


def clean_name(name: str) -> str:
    return re.sub(r"\s+", " ", name.replace("\u200b", "")).strip()


def holiday_name(d: date) -> str | None:
    for a, b, label in CONFIG["holidays"]:
        if date.fromisoformat(a) <= d <= date.fromisoformat(b):
            return label
    return None


def days_since_holiday(d: date) -> int:
    past = [(d - date.fromisoformat(b)).days for _, b, _ in CONFIG["holidays"]]
    return min([x for x in past if x > 0] or [60])


def load_hours(folder: Path) -> dict:
    """{(park index, 'YYYY-MM-DD'): (open slot, close slot)} from saved schedules."""
    hours = {}
    for f in sorted(Path(folder).glob("schedule_*.json")):
        park = int(f.stem.split("_")[1])
        for x in json.loads(f.read_text()).get("schedule", []):
            if x["type"] == "OPERATING":
                end = slot_of(x["closingTime"][11:16]) if x["closingTime"][:10] == x["date"] else NSLOT
                hours[park, x["date"]] = (slot_of(x["openingTime"][11:16]), min(end, NSLOT))
    return hours


def stuck_days(W: np.ndarray, run: int = 8, limit: float = 0.4) -> np.ndarray:
    """Days on which the feed froze: most waits of 20+ minutes sit unchanged for two hours or more."""
    flat = np.zeros(W.shape, bool)
    same = W[..., 1:] == W[..., :-1]
    length = np.ones(W.shape[:2], int)
    for s in range(1, W.shape[2]):
        length = np.where(same[..., s - 1], length + 1, 1)
        for r, j in zip(*np.nonzero(length >= run)):
            flat[r, j, s - length[r, j] + 1:s + 1] = True
    long = W >= 20
    return (flat & long).sum((0, 2)) > limit * np.maximum(1, long.sum((0, 2)))


@dataclass
class Data:
    rides: list          # names, busiest first
    park: np.ndarray     # park index of each ride
    days: list           # dates, consecutive
    W: np.ndarray        # waits [ride, day, slot], NaN when closed
    hours: dict


def load(csv_path, hours: dict, min_mean: float = 5.0) -> Data:
    x = pd.read_csv(csv_path, usecols=["date", "time", "park", "attraction", "status", "standby_wait_minutes"],
                    dtype=str)
    x["attraction"] = x.attraction.map({n: clean_name(n) for n in x.attraction.unique()})
    x = x[(x.date >= CONFIG["first_day"]) & ~x.attraction.str.contains(CONFIG["not_queues"])]
    first, last = date.fromisoformat(x.date.min()), date.fromisoformat(x.date.max())
    days = [first + timedelta(i) for i in range((last - first).days + 1)]
    x = x[x.status == "OPEN"]
    x["w"] = pd.to_numeric(x.standby_wait_minutes, errors="coerce")
    x["slot"] = x.time.map({t: slot_of(t) for t in x.time.unique()})
    x = x.dropna(subset=["w"])
    x = x[(x.slot >= 0) & (x.slot < NSLOT)]
    stats = x.groupby("attraction").w.agg(["mean", "size"])
    rides = list(stats[(stats["mean"] >= min_mean) & (stats["size"] >= 300)].sort_values("mean", ascending=False).index)
    x = x[x.attraction.isin(rides)]
    names = [p["name"] for p in CONFIG["parks"]]
    park = np.array([names.index(x.park[x.attraction == r].iloc[0]) for r in rides])
    W = np.full((len(rides), len(days), NSLOT), np.nan)
    W[x.attraction.map({r: i for i, r in enumerate(rides)}),
      x.date.map({d.isoformat(): i for i, d in enumerate(days)}), x.slot] = x.w
    for p in range(len(names)):           # drop readings outside opening hours (keep the early hotel-guest hour)
        for j, d in enumerate(days):
            o, c = hours.get((p, d.isoformat()), (4, NSLOT))
            W[park == p, j, :max(0, o - 4)] = np.nan
            W[park == p, j, c:] = np.nan
    W[:, stuck_days(W)] = np.nan
    return Data(rides, park, days, W, hours)
