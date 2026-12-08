"""The kit: group a messy account list into company families.

Three tiers, cheapest first:
  1. Safe merges, no model: rows whose cleaned name and state match exactly are merged
     automatically (the same company typed two ways).
  2. Candidates, code plus one cheap model pass: accounts that share a distinctive name word,
     or that Claude says belong to the same parent company, are put in small blocks.
  3. Judgment: Claude reads each block and groups the accounts into families, with a
     confidence and the evidence for each merge. Merges at or above the confidence line go to
     a review queue for a person to accept; nothing in tier 3 merges on its own.

Both model passes go through the Message Batches API with the instructions cached. A run is
reused when its prompts have not changed, so nothing is paid for twice.

    python scripts/map_families.py      # writes runs/map.json
"""
import hashlib
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from afm import config as C  # noqa: E402
from afm.families import UF  # noqa: E402
from afm.normalize import distinctive, norm  # noqa: E402

OUT = ROOT / "runs/map.json"
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ, PRICE_CACHE_WRITE = 4.0, 20.0, 0.20, 5.0  # $/M, Opus 5.5 list
BATCH_DISCOUNT = 0.5

PARENT_SYSTEM = """You help a sales team set up its accounts. Each account below is a company that sells IT services to the US federal government, listed with the name in the CRM and its city and state.

For each account, say whether it is owned by a larger company: a subsidiary, a division, a business that was acquired, or the same company under a former name. If so, give the ultimate parent company's usual name. If the account is itself the top company, or you do not know of a parent, give null.

Confidence is your probability, from 0 to 100, that the parent you name is right. Name a parent only when you know it; a guess from the name alone is not enough. Joint ventures are their own company: give null for them."""

JUDGE_SYSTEM = """You help a sales team set up its accounts before each account gets its own AI agent. An agent can only see activity on the accounts it owns, so every company family must be one account group: the parent company, its subsidiaries and divisions, businesses it acquired, and duplicate entries of any of them. Two different companies must never be grouped, because the agent would then act on the wrong company.

You get a small block of accounts that share a name word or a possible parent. Each account has an id, one or more names it appears under in the CRM, and its city and state. Group the accounts that belong to one family. Leave out accounts that belong to no other account in the block.

Rules:
- Same family means the same ultimate owner today. Similar names are not enough; many unrelated firms share words like "Applied" or "Allied".
- A joint venture is its own family, even when a member company's name is in it.
- A different city or state does not rule out a family; large companies have many offices.
- For each group give a confidence (your probability, 0 to 100, that every account in it has the same owner), the parent company's name, and one sentence of evidence a reviewer can check."""

PARENT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["accounts"],
    "properties": {"accounts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "parent", "confidence"],
        "properties": {"id": {"type": "string"}, "parent": {"type": ["string", "null"]},
                       "confidence": {"type": "integer"}}}}},
}
JUDGE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["groups"],
    "properties": {"groups": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["ids", "parent", "confidence", "evidence"],
        "properties": {"ids": {"type": "array", "items": {"type": "string"}},
                       "parent": {"type": "string"}, "confidence": {"type": "integer"},
                       "evidence": {"type": "string"}}}}},
}


def h(*parts):
    return hashlib.sha256("".join(parts).encode()).hexdigest()[:12]


def run_batch(client, system, schema, effort, items):
    """items: {custom_id: user_text}. Returns ({custom_id: parsed}, usage, cost)."""
    reqs = [Request(custom_id=cid, params=MessageCreateParamsNonStreaming(
        model=C.MODEL, max_tokens=16000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": text}])) for cid, text in items.items()]
    b = client.messages.batches.create(requests=reqs)
    print(f"batch {b.id}: {len(reqs)} requests")
    while True:
        b = client.messages.batches.retrieve(b.id)
        if b.processing_status == "ended":
            break
        time.sleep(20)
    out = {}
    usage = dict.fromkeys(["input_tokens", "output_tokens", "cache_read_input_tokens",
                           "cache_creation_input_tokens"], 0)
    for r in client.messages.batches.results(b.id):
        if r.result.type != "succeeded":
            out[r.custom_id] = {"error": r.result.type}
            continue
        msg = r.result.message
        for k in usage:
            usage[k] += getattr(msg.usage, k, 0) or 0
        if msg.stop_reason == "refusal":
            out[r.custom_id] = {"error": "refusal"}
            continue
        text = next((x.text for x in msg.content if x.type == "text"), "")
        try:
            out[r.custom_id] = json.loads(text)
        except json.JSONDecodeError:
            out[r.custom_id] = {"error": "bad json"}
    cost = BATCH_DISCOUNT * (usage["input_tokens"] * PRICE_IN + usage["output_tokens"] * PRICE_OUT
                             + usage["cache_read_input_tokens"] * PRICE_CACHE_READ
                             + usage["cache_creation_input_tokens"] * PRICE_CACHE_WRITE) / 1e6
    return out, usage, round(cost, 4)


def tier1(accounts):
    uf = UF([a["id"] for a in accounts])
    by_key = defaultdict(list)
    for a in accounts:
        by_key[(norm(a["name"]), a["state"])].append(a["id"])
    merges = []
    for key, ids in by_key.items():
        for other in ids[1:]:
            if uf.union(ids[0], other):
                merges.append({"a": ids[0], "b": other, "tier": "safe", "rule": "same cleaned name and state"})
    return uf, merges


def clusters_of(uf, accounts):
    by = {a["id"]: a for a in accounts}
    out = {}
    for g in uf.groups():
        g = sorted(g, key=lambda i: -by[i]["amount"])
        head = by[g[0]]
        names = []
        for i in g:
            if by[i]["name"] not in names:
                names.append(by[i]["name"])
        out[g[0]] = {"id": g[0], "rows": g, "names": names, "city": head["city"], "state": head["state"]}
    return out


def parent_text(chunk):
    return "\n".join(f"{c['id']}: {' / '.join(c['names'])} ({c['city']}, {c['state']})" for c in chunk)


def blocks_from(clusters, parents):
    """Candidate blocks: clusters sharing a rare distinctive word, or a named parent."""
    keys = defaultdict(set)
    for cid, c in clusters.items():
        for n in c["names"]:
            for t in distinctive(n):
                keys[("word", t)].add(cid)
        p = parents.get(cid)
        if p and p.get("parent") and p.get("confidence", 0) >= 50:
            pn = norm(p["parent"])
            keys[("parent", pn)].add(cid)
            for t in distinctive(p["parent"]):
                keys[("word", t)].add(cid)
    blocks, seen = [], set()
    for (kind, k), ids in sorted(keys.items(), key=lambda kv: (len(kv[1]), kv[0])):
        if len(ids) < 2:
            continue
        if kind == "word" and len(ids) > C.MAX_BLOCK:
            continue  # a word this common says nothing about ownership
        ids = sorted(ids)
        for i in range(0, len(ids), C.MAX_BLOCK):
            part = tuple(ids[i:i + C.MAX_BLOCK])
            if len(part) >= 2 and part not in seen:
                seen.add(part)
                blocks.append({"key": f"{kind}:{k}", "ids": list(part)})
    # drop blocks fully contained in a bigger one
    sets = [set(b["ids"]) for b in blocks]
    keep = [b for i, b in enumerate(blocks)
            if not any(i != j and sets[i] < sets[j] for j in range(len(blocks)))]
    return keep


def judge_text(block, clusters):
    lines = []
    for cid in block["ids"]:
        c = clusters[cid]
        lines.append(f"{cid}: {' / '.join(c['names'])} ({c['city']}, {c['state']})")
    return "Accounts:\n" + "\n".join(lines)


def main():
    accounts = json.loads((ROOT / "data/accounts.json").read_text())
    uf, safe = tier1(accounts)
    clusters = clusters_of(uf, accounts)
    print(f"{len(accounts)} rows -> {len(clusters)} after safe merges ({len(safe)} merges)")
    prev = json.loads(OUT.read_text()) if OUT.exists() else {}
    client = None
    record = {"model": C.MODEL, "safe_merges": safe, "cost_usd": {}, "usage": {}}

    # pass 1: parent names
    ordered = sorted(clusters.values(), key=lambda c: c["id"])
    chunks = {f"p{k // 40:03d}": ordered[k:k + 40] for k in range(0, len(ordered), 40)}
    items = {cid: parent_text(ch) for cid, ch in chunks.items()}
    hp = h(PARENT_SYSTEM, json.dumps(PARENT_SCHEMA), C.EFFORT_PARENT, json.dumps(items, sort_keys=True))
    if prev.get("parent_hash") == hp:
        parents = prev["parents"]
        record["cost_usd"]["parents"] = prev["cost_usd"]["parents"]
        record["usage"]["parents"] = prev["usage"]["parents"]
        print("parents: reusing")
    else:
        client = client or anthropic.Anthropic()
        res, usage, cost = run_batch(client, PARENT_SYSTEM, PARENT_SCHEMA, C.EFFORT_PARENT, items)
        parents = {}
        for out in res.values():
            for a in out.get("accounts", []):
                parents[a["id"]] = {"parent": a["parent"], "confidence": a["confidence"]}
        record["cost_usd"]["parents"], record["usage"]["parents"] = cost, usage
        print(f"parents: {sum(1 for p in parents.values() if p['parent'])} named, ${cost}")
    record["parent_hash"], record["parents"] = hp, parents

    # pass 2: judge blocks
    blocks = blocks_from(clusters, parents)
    items = {f"b{k:04d}": judge_text(b, clusters) for k, b in enumerate(blocks)}
    hj = h(JUDGE_SYSTEM, json.dumps(JUDGE_SCHEMA), C.EFFORT_JUDGE, json.dumps(items, sort_keys=True))
    print(f"{len(blocks)} blocks, sizes up to {max((len(b['ids']) for b in blocks), default=0)}")
    if prev.get("judge_hash") == hj:
        judged = prev["judged"]
        record["cost_usd"]["judge"] = prev["cost_usd"]["judge"]
        record["usage"]["judge"] = prev["usage"]["judge"]
        print("judge: reusing")
    else:
        client = client or anthropic.Anthropic()
        judged, usage, cost = run_batch(client, JUDGE_SYSTEM, JUDGE_SCHEMA, C.EFFORT_JUDGE, items)
        record["cost_usd"]["judge"], record["usage"]["judge"] = cost, usage
        print(f"judge: ${cost}")
    record["judge_hash"], record["judged"] = hj, judged
    record["blocks"] = [{"cid": f"b{k:04d}", **b} for k, b in enumerate(blocks)]
    record["clusters"] = clusters
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(record, indent=1))
    print(f"total ${sum(record['cost_usd'].values()):.2f}")


if __name__ == "__main__":
    main()
