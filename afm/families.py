"""Union-find over account rows, and pairwise scoring against true families."""
from collections import defaultdict
from itertools import combinations


class UF:
    def __init__(self, ids):
        self.p = {i: i for i in ids}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)
            return True
        return False

    def groups(self):
        g = defaultdict(list)
        for i in self.p:
            g[self.find(i)].append(i)
        return list(g.values())


def pairs_of(groups):
    s = set()
    for g in groups:
        for a, b in combinations(sorted(g), 2):
            s.add((a, b))
    return s


def score(pred_groups, truth_groups):
    """Pairwise precision and recall: did two rows that belong together end up together."""
    p, t = pairs_of(pred_groups), pairs_of(truth_groups)
    tp = len(p & t)
    return {
        "pred_pairs": len(p), "true_pairs": len(t), "correct_pairs": tp,
        "wrong_pairs": len(p - t), "missed_pairs": len(t - p),
        "precision": round(tp / len(p), 4) if p else 1.0,
        "recall": round(tp / len(t), 4) if t else 1.0,
    }


def coverage(groups, rows, truth_of):
    """For each true family with 2+ rows: share of the family's contract dollars that the
    agent owning the family's biggest row can see (its whole predicted group, same family only)."""
    gid = {}
    for k, g in enumerate(groups):
        for i in g:
            gid[i] = k
    fam = defaultdict(list)
    for r in rows:
        fam[truth_of[r["id"]]].append(r)
    out = {}
    for f, members in fam.items():
        if len(members) < 2:
            continue
        total = sum(m["amount"] for m in members)
        top = max(members, key=lambda m: m["amount"])
        seen = sum(m["amount"] for m in members if gid[m["id"]] == gid[top["id"]])
        together = sum(1 for m in members if gid[m["id"]] == gid[top["id"]])
        out[f] = {"rows": len(members), "total": total, "seen": seen,
                  "share": round(seen / total, 4) if total else 1.0,
                  "rows_together": together, "whole": together == len(members)}
    return out
