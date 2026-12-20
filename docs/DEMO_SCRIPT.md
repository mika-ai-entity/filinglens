# FilingLens — Hackathon Demo Video Script (≤ 3:00)

**Target length:** 2:50 · **Format:** 1080p screen recording of the local dashboard + terminal · **Voiceover:** one narrator.
**Setup before recording:** run the commands below, open the dashboard, and pre-open the tabs used in the shot list.

~~~bash
PYTHONPATH=. python -m filinglens.cli --offline-demo     # regenerates all 8 deck audits, stress test, scorecard
PYTHONPATH=. uvicorn filinglens.app:app --host 127.0.0.1 --port 8765
# browser tabs: http://127.0.0.1:8765/  ·  /scorecard  ·  /decks/GOOGL  ·  /decks/META
~~~

All numbers below are the verified outputs committed in reports/ (see reports/benchmark_scorecard.json).

## Shot list and narration

| Time | Shot (what is on screen) | Narration |
|---|---|---|
| 0:00–0:15 | **Hook.** Title card "FilingLens", then the Alphabet Slide 9 Google Cloud revenue chart: a tiny Q3'25 bar next to a tall Q3'26 bar. | "Alphabet's Google Cloud revenue grew 103% year over year. In this chart, the bar grew about ten times. The numbers are right. The picture isn't. FilingLens catches both kinds of problem automatically." |
| 0:15–0:30 | **Dashboard.** http://127.0.0.1:8765/ showing the six one-click cards: NVDA, JPM, TSLA, META, GOOGL and the 22.20x stress test, plus the health chips (SEC EDGAR XBRL engine, CV geometry, Nemotron status). | "FilingLens audits investor decks claim by claim against live SEC EDGAR XBRL, reconciles Non-GAAP figures across slides under Regulation G, and measures chart honesty with pixel-level computer vision." |
| 0:30–1:05 | **Live SEC XBRL verification.** Click **META**. Scroll the claim table: Q3'26 revenue $64,601M, net income $9,860M, diluted EPS $3.83, each with a green verdict and a clickable SEC accession link. Point at Q4'25 revenue $59,893M marked **FY-9M** (derived Q4). | "Every claim links to the exact SEC filing it was checked against. Meta's Q3 revenue, net income and EPS match to the dollar and cent. Q4 is never reported on its own, so FilingLens derives it as full year minus nine-month year-to-date. Meta: 15 GAAP claims verified, zero discrepancies." |
| 1:05–1:25 | **Reg G cross-slide reconciliation.** Still on META, scroll to the Non-GAAP rows: Free cash flow Q3'26 **($2,120M)**, verdict **RECONCILED NON-GAAP**, then the Slide 15 Free Cash Flow Reconciliation preview. | "Meta's free cash flow is Non-GAAP. Its Slide 15 bridge starts from operating cash flow of $32,786M, subtracts $33,942M of equipment purchases and $964M of finance-lease principal. FilingLens ties the bridge to SEC XBRL, including the lease payments from Meta's 10-Q, and confirms the ($2,120M)." |
| 1:25–1:40 | **Honest charts.** META left panel: Slide 7 net income annotated, badge **Lie Factor 0.99x · HONEST SCALE**. | "Meta's nine-quarter net income chart is drawn from zero. The measured Lie Factor is 0.99, inside Tufte's honest range." |
| 1:40–2:10 | **Tufte Lie Factor on real distorted charts.** Click **GOOGL**. Left panel annotated charts: Slide 6 revenues **1.33x mild**, Slide 9 Google Cloud revenues **9.33x TRUNCATED AXIS**, Slide 9 Cloud operating income **4.57x**, Slide 11 capex **8.46x**. Then click the **STRESS** card: **22.20x**. | "Alphabet's numbers all match SEC XBRL: revenue $127,577M, operating income $40,576M, EPS $2.12, 13 GAAP claims verified. But the geometry tells a different story. Slide 6 revenue starts at $70 billion, a mild 1.33x. The Google Cloud charts start at $15 billion and $2.5 billion, reaching 9.33x and 4.57x. The capex chart shows no axis labels at all, yet pixel measurement implies a baseline near $21 billion: 8.46x. And on our synthetic truncated-axis stress test, the Lie Factor is 22.20x. Vision-language models often miss this. Deterministic pixel geometry does not." |
| 2:10–2:30 | **Benchmark scorecard.** Open /scorecard: 8 decks, 114 claims, 97 GAAP verified, 16 Non-GAAP reconciled, 0 discrepancies, 16 real charts (12 honest, 1 mild, 3 truncated-axis alerts). | "Across eight real filers, NVIDIA, JPMorgan, Tesla, Meta, Alphabet, Apple, Microsoft and Amazon, FilingLens verified 114 claims with zero discrepancies, and flagged three real truncated-axis charts in a live mega-cap deck." |
| 2:30–2:45 | **Nemotron-3.5-Super-VL on Nebius Token Factory.** Show the mode selector switched to "Live SEC EDGAR + Nemotron-3.5-Super-VL", then the architecture strip in the README (slide images → Nemotron VL → structured claims → deterministic verification). If credits are active, upload a deck in Nemotron mode; otherwise show the health chip and the deterministic fallback note. | "For image-only decks, Nemotron-3.5-Super-VL on Nebius Token Factory reads the slides and proposes structured claims and reconciliation bridges. The math stays deterministic: XBRL tie-out, bridge arithmetic and pixel geometry decide every verdict, so a fluent but wrong model answer cannot pass." |
| 2:45–2:50 | **Close.** Dashboard with the SHA-256 evidence digest visible. | "FilingLens: every investor-deck claim, checked against the filing, with evidence you can verify. MIT licensed." |

## Recording checklist

- Use the deterministic mode for the XBRL, Reg G and Lie Factor shots so results are reproducible.
- Keep the cursor slow over verdict badges and SEC accession links.
- Zoom the browser to 110–125% so table text is readable at 1080p.
- Do not show local file paths outside the repository, API keys or environment variables.
