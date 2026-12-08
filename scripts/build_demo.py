"""Build docs/index.html from runs/results.json, then add the house chrome.

    python scripts/build_demo.py
"""
import html
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = json.loads((ROOT / "runs/results.json").read_text())
REPO = "account-family-map"


def money(x):
    x = float(x)
    if x >= 1e9:
        return f"${x/1e9:.1f}B"
    if x >= 1e6:
        return f"${x/1e6:.0f}M"
    if x >= 1e3:
        return f"${x/1e3:.0f}K"
    return f"${x:.0f}"


def pct(x):
    return f"{100*x:.0f}%"


def e(s):
    # model-written evidence can carry dashes; the house style has none
    return html.escape(str(s).replace("\u2014", ", ").replace("\u2013", "-"))


def signature_svg():
    """Split companies that end up as one account, per setup, drawn to scale."""
    rows = [("raw", "Raw account list"), ("safe", "Exact-name merges"),
            ("baseline", "Fuzzy name match"), ("kit", "This kit")]
    cov = R["coverage"]
    total = cov["raw"]["families"]
    W, left, barw, rh = 640, 170, 380, 46
    H = rh * len(rows) + 30
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Split companies that end up as one account, per setup" class="sig">']
    for k, (key, label) in enumerate(rows):
        y = 10 + k * rh
        n = cov[key]["families_whole"]
        w = barw * n / total
        fill = "var(--green)" if key == "kit" else "var(--ink-2)"
        out.append(f'<text x="0" y="{y+21}" class="lab">{label}</text>')
        out.append(f'<rect x="{left}" y="{y+6}" width="{barw}" height="22" rx="4" fill="var(--rule-soft)"/>')
        if w > 0:
            out.append(f'<rect x="{left}" y="{y+6}" width="{w:.1f}" height="22" rx="4" fill="{fill}"/>')
        out.append(f'<text x="{left+barw+12}" y="{y+22}" class="val">{n} of {total}</text>')
    out.append(f'<text x="{left}" y="{H-2}" class="axis">Bar = the {total} companies that sit in two or more rows of the list</text>')
    out.append("</svg>")
    return "".join(out)


def main():
    s, cov = R["scores"], R["coverage"]
    data = {"cards": R["cards"], "cov": cov, "scores": s}
    q_rows = []
    LABEL = {"same owner": ("ok2", "Record misses it. Sources show one owner"),
             "different owners": ("bad", "Wrong. Different owners"),
             "unclear": ("unc", "Record disagrees. Sources unclear")}
    order = {"different owners": 0, "unclear": 1, "same owner": 2}
    def qkey(q):
        if q["correct"]:
            return (3, -q["confidence"])
        return (order.get(q.get("audit", {}).get("verdict"), 1), -q["confidence"])
    for q in sorted(R["queue_items"], key=qkey):
        names = []
        for r in q["rows"]:
            if R["names"][r] not in names:
                names.append(R["names"][r])
        if q["correct"]:
            t, verdict = "ok", '<span class="v ok">Record agrees</span>'
        else:
            a = q.get("audit", {})
            t, lab = LABEL.get(a.get("verdict"), ("unc", "Record disagrees. Not checked"))
            src = a.get("source")
            link = f' <a href="{e(src)}" rel="noopener">source</a>' if src and str(src).startswith("http") else ""
            note = f'<div class="ch">{e(a["note"])}</div>' if a.get("note") else ""
            verdict = f'<span class="v {"ok" if t == "ok2" else ("bad crit" if t == "bad" else t)}">{lab}</span>{link}{note}'
            t = "bad" if t == "bad" else "disp"
        q_rows.append(f'<tr data-t="{t}"><td class="tx">{e(" + ".join(names))}</td><td>{e(q["parent"])}</td>'
                      f'<td class="n">{q["confidence"]}</td><td class="tx ch">{e(q["evidence"])}</td><td class="tx">{verdict}</td></tr>')
    u_rows = []
    for u in sorted(R["unsure_items"], key=lambda q: -q["confidence"]):
        names = " + ".join(R["names"][r] for r in u["rows"])
        verdict = "Record links them" if u["correct"] else "Record does not link them"
        u_rows.append(f'<tr><td class="tx">{e(names)}</td><td class="n">{u["confidence"]}</td><td class="tx ch">{e(u["evidence"])}</td><td>{verdict}</td></tr>')

    def srow(key, label, what):
        x = s[key]
        return (f'<tr><td><b>{label}</b><div class="ch">{what}</div></td><td class="n">{x["correct_pairs"]:,} of {x["true_pairs"]:,}</td>'
                f'<td class="n">{pct(x["recall"])}</td><td class="n">{x["wrong_pairs"]:,}</td><td class="n">{cov[key]["families_whole"]} of {cov[key]["families"]}</td></tr>')

    cost = sum(R["cost_usd"].values()) + R.get("audit_cost_usd", 0)
    chk = R.get("disputed_check", {})
    page = TEMPLATE
    rep = {
        "%ROWS%": f'{R["rows"]:,}', "%FAMS%": f'{R["multi_row_families"]:,}', "%ROWSMULTI%": f'{R["rows_in_multi"]:,}',
        "%DUPS%": f'{R["dup_rows"]:,}', "%SAFE%": f'{R["safe_merges"]:,}', "%SAFEWRONG%": str(R["safe_wrong"]),
        "%QUEUE%": str(R["queue"]), "%QOK%": str(R["queue_correct"]), "%QBAD%": str(R["queue_wrong"]),
        "%UNSURE%": str(R["unsure"]), "%UNSUREOK%": str(R["unsure_correct"]), "%BLOCKS%": str(R["blocks"]),
        "%COST%": f"${cost:.2f}", "%MAPCOST%": f'${sum(R["cost_usd"].values()):.2f}', "%AUDITCOST%": f'${R.get("audit_cost_usd", 0):.2f}',
        "%DSAME%": str(chk.get("same owner", 0)), "%DWRONG%": str(chk.get("different owners", 0)),
        "%DUNCLEAR%": str(chk.get("unclear", 0) + chk.get("not checked", 0)),
        "%QDISP%": str(R["queue_wrong"] - chk.get("different owners", 0)),
        "%WHOLEKIT%": str(R["coverage"]["kit"]["families_whole"]), "%WHOLEBASE%": str(R["coverage"]["baseline"]["families_whole"]), "%SIG%": signature_svg(), "%QROWS%": "".join(q_rows), "%UROWS%": "".join(u_rows),
        "%SCORES%": srow("raw", "Raw account list", "every row is its own account") + srow("safe", "Exact-name merges", "same cleaned name and state")
        + srow("baseline", "Fuzzy name match", "the usual CRM dedupe rule, name similarity 90 or more") + srow("kit", "This kit", "safe merges plus the reviewed queue"),
        "%DATA%": json.dumps(data),
    }
    for k, v in rep.items():
        page = page.replace(k, v)
    out = ROOT / "docs/index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page)
    subprocess.run([sys.executable, str(ROOT / "scripts/demo_chrome.py"), str(out), "--repo", REPO], check=True)
    (ROOT / "docs/.nojekyll").write_text("")
    print("wrote docs/index.html")


TEMPLATE = (ROOT / "scripts/page_template.html").read_text() if (ROOT / "scripts/page_template.html").exists() else ""

if __name__ == "__main__":
    main()
