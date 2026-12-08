"""Check the merges that the government record disagrees with, against public sources.

USAspending's parent field is filled in by the companies themselves and is often missing or
out of date, so a merge the record calls wrong may still be right. This pass gives each
disputed merge to Claude with web search and asks one question: did these businesses share
one ultimate owner during FY2025? Each answer must cite a source a person can open.

    python scripts/audit_disputed.py     # reads runs/results.json, writes runs/audit.json
"""
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from afm import config as C  # noqa: E402

OUT = ROOT / "runs/audit.json"
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ, PRICE_CACHE_WRITE = 4.0, 20.0, 0.20, 5.0
SEARCH_PRICE = 0.01  # per search
TOOLS = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 4}]

SYSTEM = """You check account records for a sales team. You get a list of businesses that a tool proposes to group as one company family, and the parent it named.

Question: during the US government's fiscal year 2025 (October 2024 to September 2025), did every business on the list have the same ultimate owner? A business that was acquired before or during that year counts as owned by the buyer. Duplicate spellings of one business count as the same business.

Search the web to check. Prefer the companies' own press releases and websites, SEC filings, and established news outlets. Then end your answer with one line of JSON and nothing after it:
{"verdict": "same owner" | "different owners" | "unclear", "owner": "<ultimate owner, or null>", "outside": ["<names on the list that do not belong, if any>"], "source": "<one URL that shows the ownership>", "note": "<one plain sentence a reviewer can check>"}

Say "unclear" when the sources do not settle it. Do not guess."""


def disputed(R):
    """Disputed queue merges, one per row set, dropping any whose rows sit inside a larger one."""
    seen = {}
    for q in R["queue_items"]:
        if not q["correct"]:
            seen.setdefault(frozenset(q["rows"]), q)
    keys = sorted(seen, key=len, reverse=True)
    keep = []
    for k in keys:
        if not any(k < big for big in keep):
            keep.append(k)
    return [seen[k] for k in keep]


def prompt_for(q, R):
    names = []
    for r in q["rows"]:
        n = R["names"][r]
        if n not in names:
            names.append(n)
    lines = "\n".join(f"- {n}" for n in names)
    return f"Proposed parent: {q['parent']}\nBusinesses:\n{lines}"


def parse(msg):
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    found = re.findall(r"\{[^{}]*\"verdict\"[^{}]*(?:\[[^\]]*\][^{}]*)?\}", text, re.S)
    if not found:
        return {"verdict": "unclear", "note": "no answer parsed", "source": None, "owner": None, "outside": []}
    try:
        return json.loads(found[-1])
    except json.JSONDecodeError:
        return {"verdict": "unclear", "note": "no answer parsed", "source": None, "owner": None, "outside": []}


def add_usage(usage, msg):
    for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
        usage[k] += getattr(msg.usage, k, 0) or 0
    stu = getattr(msg.usage, "server_tool_use", None)
    usage["searches"] += (getattr(stu, "web_search_requests", 0) or 0) if stu else 0


def params(messages):
    return dict(model=C.MODEL, max_tokens=8000,
                system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
                output_config={"effort": "medium"}, tools=TOOLS, messages=messages)


def main():
    R = json.loads((ROOT / "runs/results.json").read_text())
    items = {f"d{n:03d}": (q, prompt_for(q, R)) for n, q in enumerate(disputed(R))}
    h = hashlib.sha256((SYSTEM + C.MODEL + json.dumps([p for _, p in items.values()])).encode()).hexdigest()[:16]
    if OUT.exists():
        old = json.loads(OUT.read_text())
        if old.get("hash") == h:
            print("audit unchanged, reusing", OUT)
            return
    client = anthropic.Anthropic()
    reqs = [Request(custom_id=cid, params=MessageCreateParamsNonStreaming(
        **params([{"role": "user", "content": p}]))) for cid, (_, p) in items.items()]
    b = client.messages.batches.create(requests=reqs)
    print(f"batch {b.id}: {len(reqs)} requests")
    while client.messages.batches.retrieve(b.id).processing_status != "ended":
        time.sleep(20)
    usage = dict.fromkeys(["input_tokens", "output_tokens", "cache_read_input_tokens",
                           "cache_creation_input_tokens", "searches"], 0)
    batch_usage = dict(usage)
    live_usage = dict(usage)
    answers = {}
    for r in client.messages.batches.results(b.id):
        cid = r.custom_id
        if r.result.type != "succeeded":
            answers[cid] = {"verdict": "unclear", "note": f"request {r.result.type}"}
            continue
        msg = r.result.message
        add_usage(batch_usage, msg)
        messages = [{"role": "user", "content": items[cid][1]}]
        # a long search turn can pause; continue it outside the batch
        tries = 0
        while msg.stop_reason == "pause_turn" and tries < 3:
            messages = messages + [{"role": "assistant", "content": msg.content}]
            msg = client.messages.create(**params(messages))
            add_usage(live_usage, msg)
            tries += 1
        answers[cid] = parse(msg)
    def dollars(u, factor):
        return factor * (u["input_tokens"] * PRICE_IN + u["output_tokens"] * PRICE_OUT
                         + u["cache_read_input_tokens"] * PRICE_CACHE_READ
                         + u["cache_creation_input_tokens"] * PRICE_CACHE_WRITE) / 1e6 + u["searches"] * SEARCH_PRICE
    cost = round(dollars(batch_usage, 0.5) + dollars(live_usage, 1.0), 4)
    out = []
    for cid, (q, p) in items.items():
        a = answers.get(cid, {"verdict": "unclear", "note": "missing"})
        out.append({"id": cid, "rows": q["rows"], "parent": q["parent"], "confidence": q["confidence"], **a})
    for k in usage:
        usage[k] = batch_usage[k] + live_usage[k]
    OUT.write_text(json.dumps({"hash": h, "model": C.MODEL, "cost_usd": cost, "usage": usage, "items": out}, indent=1))
    tally = {}
    for o in out:
        tally[o.get("verdict")] = tally.get(o.get("verdict"), 0) + 1
    print(tally, f"${cost}")


if __name__ == "__main__":
    main()
