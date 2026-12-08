"""Score the kit, a name-match baseline and the raw list against the answer key.

    python scripts/evaluate.py     # writes runs/results.json
"""
import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from rapidfuzz import fuzz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from afm import config as C  # noqa: E402
from afm.families import UF, coverage, score  # noqa: E402
from afm.normalize import distinctive, norm  # noqa: E402


def main():
    accounts = json.loads((ROOT / "data/accounts.json").read_text())
    truth = json.loads((ROOT / "data/truth.json").read_text())
    m = json.loads((ROOT / "runs/map.json").read_text())
    by = {a["id"]: a for a in accounts}
    ids = [a["id"] for a in accounts]
    fam_of = {i: truth[i]["family"] for i in ids}
    true_groups = defaultdict(list)
    for i in ids:
        true_groups[fam_of[i]].append(i)
    true_groups = list(true_groups.values())

    # raw list: every row is its own account
    raw = [[i] for i in ids]

    # tier 1 only
    uf1 = UF(ids)
    for s in m["safe_merges"]:
        uf1.union(s["a"], s["b"])
    safe_groups = uf1.groups()

    # name-match baseline: the usual CRM dedupe rule (fuzzy name >= 90 among rows sharing a word)
    ufb = UF(ids)
    word = defaultdict(list)
    for a in accounts:
        for t in distinctive(a["name"]):
            word[t].append(a["id"])
    for t, members in word.items():
        if len(members) > 200:
            continue
        for x, y in combinations(members, 2):
            if fuzz.token_set_ratio(norm(by[x]["name"]), norm(by[y]["name"])) >= 90:
                ufb.union(x, y)
    base_groups = ufb.groups()

    # the kit: safe merges plus every judged merge at or above the line (accepted by a reviewer)
    clusters = m["clusters"]
    queue, unsure = [], []
    for b in m["blocks"]:
        out = m["judged"].get(b["cid"], {})
        for g in out.get("groups", []):
            gids = [c for c in g["ids"] if c in clusters]
            if len(gids) < 2:
                continue
            item = {"block": b["cid"], "clusters": gids, "parent": g["parent"],
                    "confidence": g["confidence"], "evidence": g["evidence"]}
            (queue if g["confidence"] >= C.SUGGEST_MIN else unsure).append(item)
    ufk = UF(ids)
    for g in safe_groups:
        for x in g[1:]:
            ufk.union(g[0], x)
    for q in queue:
        heads = q["clusters"]
        rows = [r for c in heads for r in clusters[c]["rows"]]
        fams = {fam_of[r] for r in rows}
        q["correct"] = len(fams) == 1
        q["rows"] = rows
        for c in heads[1:]:
            ufk.union(clusters[heads[0]]["rows"][0], clusters[c]["rows"][0])
    for u in unsure:
        rows = [r for c in u["clusters"] for r in clusters[c]["rows"]]
        u["correct"] = len({fam_of[r] for r in rows}) == 1
        u["rows"] = rows
    kit_groups = ufk.groups()

    setups = {"raw": raw, "safe": safe_groups, "baseline": base_groups, "kit": kit_groups}
    scores = {k: score(v, true_groups) for k, v in setups.items()}
    cov = {k: coverage(v, accounts, fam_of) for k, v in setups.items()}

    def cov_summary(c):
        fams = list(c.values())
        tot = sum(f["total"] for f in fams)
        seen = sum(f["seen"] for f in fams)
        whole = sum(1 for f in fams if f["whole"])
        return {"families": len(fams), "dollars": round(tot, 2), "dollars_seen": round(seen, 2),
                "share": round(seen / tot, 4) if tot else 1.0, "families_whole": whole}

    # family cards for the page: every true family with 2+ rows
    gid = {k: {i: n for n, g in enumerate(v) for i in g} for k, v in setups.items()}
    cards = []
    for g in true_groups:
        if len(g) < 2:
            continue
        g = sorted(g, key=lambda i: -by[i]["amount"])
        top = g[0]
        card = {"family": truth[top]["family_name"], "rows": []}
        for i in g:
            card["rows"].append({"id": i, "name": by[i]["name"], "city": by[i]["city"], "state": by[i]["state"],
                                 "amount": by[i]["amount"], "source": truth[i]["source"],
                                 "kit_with_top": gid["kit"][i] == gid["kit"][top],
                                 "base_with_top": gid["baseline"][i] == gid["baseline"][top],
                                 "safe_with_top": gid["safe"][i] == gid["safe"][top]})
        fam = truth[top]["family"]
        card.update({k: cov[k][fam]["share"] for k in setups})
        card.update({k + "_whole": cov[k][fam]["whole"] for k in setups})
        card["total"] = cov["raw"][fam]["total"]
        cards.append(card)
    cards.sort(key=lambda c: -c["total"])

    # one line per merge for review: drop repeats and merges contained in a larger one
    by_rows = {}
    for q in queue:
        by_rows.setdefault(frozenset(q["rows"]), q)
    keys = sorted(by_rows, key=len, reverse=True)
    keep = []
    for k in keys:
        if not any(k < big for big in keep):
            keep.append(k)
    queue = [by_rows[k] for k in keep]
    by_rows = {}
    for u in unsure:
        by_rows.setdefault(frozenset(u["rows"]), u)
    unsure = list(by_rows.values())

    # merges the record calls wrong, checked against public sources (scripts/audit_disputed.py)
    audit_path = ROOT / "runs/audit.json"
    audit = json.loads(audit_path.read_text()) if audit_path.exists() else None
    if audit:
        verdict = {frozenset(a["rows"]): a for a in audit["items"]}
        for q in queue:
            if q["correct"]:
                continue
            a = verdict.get(frozenset(q["rows"]))
            if a:
                q["audit"] = {k: a.get(k) for k in ("verdict", "owner", "outside", "source", "note")}

    wrong = [q for q in queue if not q["correct"]]
    tally = {}
    for q in wrong:
        v = q.get("audit", {}).get("verdict", "not checked")
        tally[v] = tally.get(v, 0) + 1
    res = {
        "fiscal_year": C.FISCAL_YEAR, "naics": C.NAICS_PREFIX, "model": m["model"],
        "rows": len(accounts), "families": len(true_groups),
        "multi_row_families": sum(1 for g in true_groups if len(g) > 1),
        "rows_in_multi": sum(len(g) for g in true_groups if len(g) > 1),
        "dup_rows": sum(1 for i in ids if truth[i]["source"] != "award name"),
        "safe_merges": len(m["safe_merges"]),
        "safe_wrong": sum(1 for s in m["safe_merges"] if fam_of[s["a"]] != fam_of[s["b"]]),
        "blocks": len(m["blocks"]),
        "queue": len(queue), "queue_correct": len(queue) - len(wrong), "queue_wrong": len(wrong),
        "unsure": len(unsure), "unsure_correct": sum(1 for u in unsure if u["correct"]),
        "scores": scores, "coverage": {k: cov_summary(v) for k, v in cov.items()},
        "disputed_check": tally,
        "audit_cost_usd": audit["cost_usd"] if audit else 0,
        "cost_usd": m["cost_usd"], "usage": m["usage"],
        "queue_items": queue, "unsure_items": unsure, "cards": cards,
        "names": {i: by[i]["name"] for i in ids},
    }
    (ROOT / "runs/results.json").write_text(json.dumps(res, indent=1))
    for k in setups:
        print(k, scores[k], res["coverage"][k])
    print("disputed check", tally)
    print(f"queue {len(queue)} ({len(wrong)} wrong), unsure {len(unsure)}, safe wrong {res['safe_wrong']}")


if __name__ == "__main__":
    main()
