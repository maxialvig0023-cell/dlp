"""Download the wait archive and opening hours into data/ (never committed)."""
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from data import CONFIG

OUT = Path(__file__).parent.parent / "data"
API = "https://api.themeparks.wiki/v1/entity"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "wait-forecast"})
    return urllib.request.urlopen(req, timeout=90).read()


def months():
    d, end = date.fromisoformat(CONFIG["first_day"]).replace(day=1), date.today() + timedelta(31)
    while d <= end:
        yield d
        d = (d + timedelta(32)).replace(day=1)


def main():
    OUT.mkdir(exist_ok=True)
    jobs = {"waits.csv": CONFIG["archive_url"]}
    for i, p in enumerate(CONFIG["parks"]):
        jobs[f"live_{i}.json"] = f"{API}/{p['id']}/live"
        for m in months():
            jobs[f"schedule_{i}_{m:%Y%m}.json"] = f"{API}/{p['id']}/schedule/{m.year}/{m:%m}"
    with ThreadPoolExecutor(6) as ex:
        for name, body in zip(jobs, ex.map(get, jobs.values())):
            if name.endswith(".json"):
                json.loads(body)          # refuse to save an error page
            (OUT / name).write_bytes(body)
    print(f"saved {len(jobs)} files")


if __name__ == "__main__":
    main()
