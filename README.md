# account-family-map

Groups a messy account list into company families before each account gets its own AI agent, so one agent sees the whole company instead of a slice of it.

Results page: https://pranavgudise.dev/account-family-map/

## What it does

A per-account agent only sees activity on the account it owns. When a company's parent, its subsidiaries and an old spelling of its name sit in separate CRM rows, each row gets its own agent and none of them sees the pattern. This kit works in three tiers, cheapest first.

1. **Exact-name merges.** Code only. Rows whose cleaned name and state match merge on their own.
2. **Candidate blocks.** Rows that share a rare name word, or a parent company Claude can name, go into small blocks.
3. **Review queue.** Claude groups each block into families, with a confidence and one line of evidence a reviewer can check. Merges at 70 or more go to a person. Nothing in this tier merges on its own.

## Results on real data

The list is 1,498 of the top 1,500 recipients of FY2025 federal contract dollars in NAICS 5415 (computer systems design) from USAspending.gov, plus 492 rows for other names those companies have used, 1,990 rows in all. 453 companies sit in two or more rows. The kit reads only what a CRM would hold (name, city, state). USAspending's parent field is the answer key.

| Setup | Split companies made whole | Same-company row pairs joined |
|---|---|---|
| Raw list | 0 of 453 | 0% |
| Exact-name merges only | 2 of 453 | 3% |
| Fuzzy name match (90+) | 135 of 453 | 38% |
| This kit | 222 of 453 | 59% |

The review queue held 247 merges. The record agrees with 203. The record's parent field is self-reported and often stale, so the 44 it disputes were each checked again by Claude with web search, with a source link per answer. Sources support one owner for 32 of them, a few with one row still to confirm (Oracle and Cerner, Guidehouse and Navigant, Blue Yonder and One Network, many Alaska Native corporation subsidiaries), 4 were wrong (AT&T Government Solutions now belongs to Tyto Athene, for example), and 8 were unclear. The fuzzy baseline's disputed pairs were not checked the same way.

Even exact-name merging needs a look. The record disputes 9 of the 32 exact merges, mostly stale records, but in two of them an old Leidos entity still carries the name Science Applications International Corporation, so the exact-name tier merges it with today's SAIC.

Model cost: $1.60 to map the whole list (Message Batches API, cached instructions, Claude Opus 5.5) and $3.37 for the source check.

## Run it yourself

Python 3.12 and an Anthropic API key. USAspending can rate-limit; the fetch backs off on its own.

```
pip install -r requirements.txt
python scripts/fetch_usaspending.py
python scripts/prepare.py
python scripts/map_families.py
python scripts/evaluate.py
python scripts/audit_disputed.py
python scripts/evaluate.py
python scripts/build_demo.py
```

Runs are reused when the prompts have not changed, so nothing is paid for twice. The `record` workflow runs the same steps in GitHub Actions.
