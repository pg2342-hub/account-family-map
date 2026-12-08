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
    return html.escape(str(s))


def signature_svg():
    """Contract dollars of split families that one owner can see, per setup, drawn to scale."""
    rows = [("raw", "Raw account list"), ("safe", "Safe merges only"),
            ("baseline", "Fuzzy name match"), ("kit", "This kit")]
    cov = R["coverage"]
    total = cov["raw"]["dollars"]
    W, left, barw, rh = 640, 170, 400, 46
    H = rh * len(rows) + 30
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Share of split families\' contract dollars one owner can see" class="sig">']
    for k, (key, label) in enumerate(rows):
        y = 10 + k * rh
        share = cov[key]["share"]
        w = barw * share
        fill = "var(--green)" if key == "kit" else ("var(--ink)" if key == "raw" else "var(--ink-2)")
        out.append(f'<text x="0" y="{y+21}" class="lab">{label}</text>')
        out.append(f'<rect x="{left}" y="{y+6}" width="{barw}" height="22" rx="4" fill="var(--rule-soft)"/>')
        out.append(f'<rect x="{left}" y="{y+6}" width="{w:.1f}" height="22" rx="4" fill="{fill}"/>')
        out.append(f'<text x="{left+barw+12}" y="{y+22}" class="val">{pct(share)}</text>')
    out.append(f'<text x="{left}" y="{H-2}" class="axis">Bar = {money(total)} of FY2025 contract dollars across {cov["raw"]["families"]} families that appear as 2+ rows</text>')
    out.append("</svg>")
    return "".join(out)


def main():
    s, cov = R["scores"], R["coverage"]
    data = {"cards": R["cards"], "cov": cov, "scores": s}
    q_rows = []
    for q in sorted(R["queue_items"], key=lambda q: (q["correct"], -q["confidence"])):
        names = " + ".join(R["names"][r] for r in q["rows"])
        verdict = '<span class="v ok">Same family</span>' if q["correct"] else '<span class="v bad">Wrong: different owners</span>'
        q_rows.append(f'<tr data-t="{"ok" if q["correct"] else "bad"}"><td class="tx">{e(names)}</td><td>{e(q["parent"])}</td>'
                      f'<td class="n">{q["confidence"]}</td><td class="tx ch">{e(q["evidence"])}</td><td>{verdict}</td></tr>')
    u_rows = []
    for u in sorted(R["unsure_items"], key=lambda q: -q["confidence"]):
        names = " + ".join(R["names"][r] for r in u["rows"])
        verdict = "Same family" if u["correct"] else "Different owners"
        u_rows.append(f'<tr><td class="tx">{e(names)}</td><td class="n">{u["confidence"]}</td><td class="tx ch">{e(u["evidence"])}</td><td>{verdict}</td></tr>')

    def srow(key, label, what):
        x = s[key]
        return (f'<tr><td><b>{label}</b><div class="ch">{what}</div></td><td class="n">{x["correct_pairs"]:,} of {x["true_pairs"]:,}</td>'
                f'<td class="n">{pct(x["recall"])}</td><td class="n">{x["wrong_pairs"]:,}</td><td class="n">{pct(cov[key]["share"])}</td></tr>')

    cost = sum(R["cost_usd"].values())
    page = TEMPLATE
    rep = {
        "%ROWS%": f'{R["rows"]:,}', "%FAMS%": f'{R["multi_row_families"]:,}', "%ROWSMULTI%": f'{R["rows_in_multi"]:,}',
        "%DUPS%": f'{R["dup_rows"]:,}', "%SAFE%": f'{R["safe_merges"]:,}', "%SAFEWRONG%": str(R["safe_wrong"]),
        "%QUEUE%": str(R["queue"]), "%QOK%": str(R["queue_correct"]), "%QBAD%": str(R["queue_wrong"]),
        "%UNSURE%": str(R["unsure"]), "%UNSUREOK%": str(R["unsure_correct"]), "%BLOCKS%": str(R["blocks"]),
        "%COST%": f"${cost:.2f}", "%SIG%": signature_svg(), "%QROWS%": "".join(q_rows), "%UROWS%": "".join(u_rows),
        "%SCORES%": srow("raw", "Raw account list", "every row is its own account") + srow("safe", "Safe merges only", "same cleaned name and state")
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
