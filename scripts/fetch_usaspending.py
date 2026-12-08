"""Pull the account list from USAspending.

1. The top recipients of FY2025 federal contract dollars in NAICS 5415 (computer systems
   design and related services), as they appear on awards.
2. Each recipient's profile: UEI, other names it has used, address, and its parent company.

    python scripts/fetch_usaspending.py      # writes data/raw/recipients.json, data/raw/profiles.json
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from afm import config as C  # noqa: E402

API = "https://api.usaspending.gov/api/v2"
RAW = ROOT / "data/raw"
S = requests.Session()
S.headers["User-Agent"] = "account-family-map (public research build)"


def post(path, body):
    for k in range(5):
        r = S.post(f"{API}{path}", json=body, timeout=120)
        if r.status_code == 200:
            return r.json()
        time.sleep(3 * (k + 1))
    r.raise_for_status()


def get(path):
    """GET with backoff. USAspending answers 403 when called too fast; wait and retry."""
    for k in range(6):
        r = S.get(f"{API}{path}", timeout=60)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return None
        time.sleep(10 * (k + 1) if r.status_code in (403, 429) else 3 * (k + 1))
    print(f"gave up on {path}: {r.status_code}", flush=True)
    return None


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    filters = {"time_period": [C.TIME_PERIOD], "award_type_codes": ["A", "B", "C", "D"],
               "naics_codes": {"require": [C.NAICS_PREFIX]}}
    rows, page = [], 1
    while len(rows) < C.TOP_N:
        res = post("/search/spending_by_category/recipient/",
                   {"filters": filters, "category": "recipient", "limit": 100, "page": page})
        batch = res.get("results", [])
        if not batch:
            break
        rows += batch
        if not res.get("page_metadata", {}).get("hasNext", True):
            break
        page += 1
    rows = rows[: C.TOP_N]
    print(f"{len(rows)} recipients; sample keys {sorted(rows[0].keys())}")
    (RAW / "recipients.json").write_text(json.dumps({"filters": filters, "results": rows}, indent=1))

    cache = RAW / "profiles.json"
    profiles = json.loads(cache.read_text()) if cache.exists() else {}
    todo = [r["recipient_id"] for r in rows if r.get("recipient_id") and r["recipient_id"] not in profiles]
    with ThreadPoolExecutor(max_workers=2) as ex:
        for k, (rid, prof) in enumerate(zip(todo, ex.map(lambda x: get(f"/recipient/{x}/?year=all"), todo))):
            profiles[rid] = prof
            if k % 250 == 0:
                print(f"profiles {k}/{len(todo)}", flush=True)
    cache.write_text(json.dumps(profiles, indent=1))
    print(f"{sum(1 for v in profiles.values() if v)} profiles")


if __name__ == "__main__":
    main()
