"""Turn the pull into an account list that looks like a CRM export, plus the answer key.

Each account row has only what a CRM would hold: a name and a city and state. The UEI and
parent stay in the answer key, which the kit never reads.

- One row per recipient, under the name on its awards.
- Plus one extra row for each recipient that has used another name that reads differently
  (a real duplicate: the same company entered twice under two spellings or an old name).

    python scripts/prepare.py    # writes data/accounts.json, data/truth.json
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from afm.families import UF  # noqa: E402
from afm.normalize import norm  # noqa: E402

RAW = ROOT / "data/raw"


def main():
    rec = json.loads((RAW / "recipients.json").read_text())["results"]
    prof = json.loads((RAW / "profiles.json").read_text())
    accounts, truth, skipped = [], {}, 0
    for r in rec:
        p = prof.get(r.get("recipient_id") or "")
        if not p or not p.get("uei"):
            skipped += 1
            continue
        loc = p.get("location") or {}
        level = p.get("recipient_level") or r["recipient_id"][-1]
        family = (p.get("parent_uei") or p["uei"]) if level == "C" else p["uei"]
        family_name = (p.get("parent_name") or p.get("name")) if level == "C" else p.get("name")
        base = {"city": (loc.get("city_name") or "").title(), "state": loc.get("state_code") or "",
                "country": loc.get("country_code") or ""}
        aid = f"A{len(accounts) + 1:04d}"
        name = r.get("name") or p.get("name")
        accounts.append({"id": aid, "name": name, **base, "amount": round(float(r.get("amount") or 0), 2)})
        truth[aid] = {"uei": p["uei"], "family": family, "family_name": family_name,
                      "level": level, "source": "award name"}
        alts = [a for a in (p.get("alternate_names") or []) if a and norm(a) != norm(name)]
        if alts:
            aid2 = f"A{len(accounts) + 1:04d}"
            accounts.append({"id": aid2, "name": alts[0], **base, "amount": 0.0})
            truth[aid2] = {"uei": p["uei"], "family": family, "family_name": family_name,
                           "level": level, "source": "other name it has used"}
    # The answer key. USAspending links each child UEI to a parent UEI, but the same parent
    # often shows up under several UEIs (one per registration). Two rows are one family when
    # their parent UEIs match or their parent names match once cleaned.
    uf = UF(sorted({t["family"] for t in truth.values()}))
    by_name = {}
    for t in truth.values():
        k = norm(t["family_name"] or "")
        if k:
            if k in by_name:
                uf.union(by_name[k], t["family"])
            else:
                by_name[k] = t["family"]
    for t in truth.values():
        t["record_parent_uei"] = t["family"]
        t["family"] = uf.find(t["family"])
    (ROOT / "data/accounts.json").write_text(json.dumps(accounts, indent=1))
    (ROOT / "data/truth.json").write_text(json.dumps(truth, indent=1))
    fams = {}
    for t in truth.values():
        fams.setdefault(t["family"], 0)
        fams[t["family"]] += 1
    multi = sum(1 for v in fams.values() if v > 1)
    print(f"{len(accounts)} rows, {skipped} recipients without a profile, {len(fams)} families, "
          f"{multi} with 2+ rows covering {sum(v for v in fams.values() if v > 1)} rows")


if __name__ == "__main__":
    main()
