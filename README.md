# FilingLens — Multimodal SEC EDGAR Auditor for Investor Decks

[![CI](https://github.com/mika-ai-entity/filinglens/actions/workflows/ci.yml/badge.svg)](https://github.com/mika-ai-entity/filinglens/actions/workflows/ci.yml)

**Live demo (GitHub Pages):** https://mika-ai-entity.github.io/filinglens/ · [8-company SEC EDGAR benchmark scorecard](https://mika-ai-entity.github.io/filinglens/scorecard.html)

**Live any-ticker app (Modal):** https://mika-ai-entity--filinglens-web.us-east.modal.run/ · e.g. live SEC EDGAR XBRL snapshot for [NFLX](https://mika-ai-entity--filinglens-web.us-east.modal.run/api/edgar/NFLX) or [AMD](https://mika-ai-entity--filinglens-web.us-east.modal.run/api/edgar/AMD)

**Nebius AI Builder Hackathon entry** · MIT License · Built with `nvidia/Nemotron-3.5-Super-VL`

FilingLens audits investor presentations (earnings decks, roadshow slides, financial supplements) claim by claim against **live SEC EDGAR XBRL**, checks **GAAP-to-Non-GAAP (SEC Regulation G) reconciliation across slides**, and measures **chart honesty with deterministic computer-vision geometry (Tufte's Lie Factor)**. Every audit produces a side-by-side visual evidence report and a content-addressed **SHA-256 JSON evidence digest** with clickable SEC filing links.

---

## Screenshots

**Interactive dashboard**: eight pre-loaded SEC-audited decks plus the 22.20x truncated-axis stress test, live ticker and PDF audit runner, embedded evidence report:

![FilingLens dashboard](docs/images/webapp_screenshot.png)

**NVIDIA audit evidence report** — claim-by-claim SEC EDGAR XBRL verdicts with accession links, annotated CV chart overlays, and the SHA-256 evidence digest:

![NVIDIA audit evidence report](docs/images/nvda_audit_report_screenshot.png)

## Browser-side chart screenshot inspector

The [live demo](https://mika-ai-entity.github.io/filinglens/#inspector) includes **Upload & measure any chart screenshot**, a 100% client-side HTML5 canvas tool next to the numeric Tufte Lie Factor calculator:

- Drop or pick any PNG/JPG chart screenshot, or load a built-in real preset: Alphabet Google Cloud revenue (9.33x), Alphabet capex (8.46x), NVIDIA buybacks (1.05x), or the truncated-axis stress test (22.20x).
- Click and drag vertically over Bar A and Bar B. Colour-coded overlay boxes show each measured pixel height live; Reset clears the measurements.
- Enter the two stated values and the page immediately shows the Lie Factor (graphic effect / data effect), a visual bar comparison and a verdict badge (**HONEST SCALE** or **TRUNCATED-AXIS DISTORTION**). Nothing is uploaded; no backend is called.

## The problem

Investors, analysts and compliance teams read dozens of slides per earnings season. Headline numbers can be:

- **Wrong period** — a quarterly figure confused with year-to-date, or a Q4 that is never reported standalone (it must be derived as FY − 9M YTD).
- **Non-GAAP without context** — adjusted EPS, Adjusted EBITDA, free cash flow or "managed" revenue presented far from their GAAP reconciliation.
- **Visually distorted** — truncated or non-zero-baseline bar charts that exaggerate small changes.

## Why FilingLens beats general-purpose chat assistants (ChatGPT, Claude, Gemini)

| Capability | Generic chat + PDF upload | FilingLens |
|---|---|---|
| Source of truth | Model memory / web snippets, no accession-level provenance | Live `data.sec.gov` XBRL companyfacts with accession number + SEC filing URL per claim |
| Quarterly / Q4 / YTD handling | Frequently mixes 3M, 6M, 9M and FY rows | Duration-window matching, derived Q4 (FY − 9M), derived Q2/Q3 cash flow (YTD differencing), restatement-safe latest-`filed` selection |
| Chart distortion | VLMs remain vulnerable to truncated/inverted axes (VisDeception, 2026) | Pixel-level bar segmentation + Tufte Lie Factor; VLM output never trusted for geometry |
| Non-GAAP | Often flags legitimate Non-GAAP slides as errors | Cross-slide Reg G bridge tie-out (GAAP anchor verified vs XBRL, adjustments summed, prominence check) |
| Evidence | Free-text answer | SHA-256 digest over canonical JSON, annotated chart overlays, reproducible reports |
| Sector awareness | — | Bank issuers (e.g., JPM) handled; non-applicable metrics return `NOT_APPLICABLE_FOR_SECTOR` |

## How it works

```mermaid
flowchart LR
    A[Investor deck PDF] --> B[Render slides<br/>pdftoppm / embedded images]
    A --> T[Text-layer table extraction<br/>deterministic mode]
    B --> C[nvidia/Nemotron-3.5-Super-VL<br/>Nebius Token Factory or self-hosted vLLM]
    C -->|structured JSON claims + Reg G bridges| D[Claim set]
    T --> D
    D --> E[SEC EDGAR XBRL engine<br/>ticker→CIK · duration windows · derived Q4/YTD · scale normalization]
    D --> F[Cross-slide Reg G auditor<br/>GAAP anchor ↔ adjustments ↔ Non-GAAP]
    B --> G[CV chart geometry<br/>bar segmentation · baseline · Tufte Lie Factor]
    E --> H[Verdicts per claim]
    F --> H
    G --> H
    H --> I[Visual HTML evidence report<br/>+ SHA-256 JSON digest]
    I --> J[FastAPI dashboard]
```

**Division of labour:** Nemotron-3.5-Super-VL reads slide images (including image-only decks) and proposes structured claims and reconciliation bridges; all numeric verification is deterministic (XBRL math, bridge arithmetic, pixel geometry). Without an API key, FilingLens runs fully in **Deterministic Live XBRL + CV Geometry** mode.

## Verified live benchmark: 8 real public decks, live SEC EDGAR, 20 Dec 2026

| Ticker | Deck | Sector | Claims | GAAP verified | Non-GAAP Reg G bridges | Chart Lie Factor (CV) | Discrepancies |
|---|---|---|---|---|---|---|---|
| NVDA | NVIDIA 2026 Non-Deal Roadshow, Sept 2026 | Semiconductors | 7 | 6 | 1 (Non-GAAP gross margin 71.3%) | Slide 6 buybacks **1.05x** (honest) | 0 |
| JPM | JPMorgan Chase 4Q25 Earnings Release Financial Supplement | Bank | 6 | 4 (+1 sector N/A) | 1 (Managed revenue, Slide 8 FTE bridge +$969M) | n/a | 0 |
| TSLA | Tesla Q3 2026 Update (SEC 8-K Exhibit 99.1) | Automotive / Energy | 19 | 14 | 5 (Non-GAAP net income, FCF, Adjusted EBITDA) | Slide 23 vehicle deliveries **1.00x** (honest) | 0 |
| META | Meta Q3 2026 Earnings Presentation | Internet / Platforms | 17 | 15 | 2 (FCF Q3'26 and Q2'26, Slide 15 bridge incl. finance-lease principal) | Slide 7 net income **0.99x**, Slide 8 diluted EPS **1.02x**, Slide 9 capex **1.00x** (all honest) | 0 |
| GOOGL | Alphabet Q3 2026 Earnings Slides | Internet / Cloud | 15 | 13 | 2 (FCF Q3'26 and Q2'26, Slide 13 reconciliation) | Slide 6 revenue **1.33x** (mild, axis starts at $70B); Slide 6 operating income **1.02x** (honest); Slide 9 Google Cloud revenue **9.33x** and Cloud operating income **4.57x** (truncated axes); Slide 11 capex **8.46x** (no axis labels) | 0 |
| AAPL | Apple FY2026 Q4 Earnings Release (SEC 8-K Exhibit 99.1) | Consumer Technology | 17 | 17 | 0 | n/a (Apple publishes no earnings slides) | 0 |
| MSFT | Microsoft FY27 Q1 Earnings Call Slides | Software / Cloud | 16 | 13 | 3 (free cash flow $18.6B; Non-GAAP net income $36.4B and diluted EPS $4.89 excluding OpenAI impact) | Slide 7 Agents and Infra segment revenue **1.01x**, Slide 10 Devices and Consumer segment revenue **1.00x** (both honest) | 0 |
| AMZN | Amazon Q3 2026 Webcast Slides | E-commerce / Cloud | 17 | 15 | 2 (TTM free cash flow $(42.4)B, headline and slide table) | Slide 3 net sales **0.99x**, Slide 5 operating income **0.98x**, Slide 7 net income **1.00x**, Slide 8 TTM net income **1.00x** (all honest) | 0 |
| **Total** | 8 decks | | **114** | **97** | **16** | 16 real charts: 12 honest, 1 mild, 3 truncated-axis alerts | **0** |

Synthetic control: the truncated-axis stress test (y-axis starts at $88B) scores Lie Factor **22.20x** (alert). The full scorecard with evidence digests is served at `/scorecard` ([HTML](reports/benchmark_scorecard.html), [JSON](reports/benchmark_scorecard.json)).

![FilingLens benchmark scorecard](docs/images/benchmark_scorecard_screenshot.png)

**Meta Q3 2026 highlights:** revenue $64,601M, income from operations $12,988M, net income $9,860M and diluted EPS $3.83 matched SEC XBRL; Q4'25 revenue $59,893M and net income $22,768M derived as FY − 9M YTD; operating cash flow $32,786M (XBRL $32,785M, YTD-derived) and PP&E purchases $33,942M. Meta defines free cash flow as operating cash flow − PP&E purchases − finance-lease principal payments; Q3'26 FCF ($2,120M) reconciles as −$1,157M − $964M, with the $964M lease principal confirmed from XBRL `FinanceLeasePrincipalPayments` (9M YTD $2,769M − 6M YTD $1,805M).

**Alphabet Q3 2026 highlights:** revenue $127,577M (Q3'25 $102,346M), operating income $40,576M, operating margin 31.8%, diluted EPS $2.12 matched SEC XBRL; capex $51,355M, $44,924M and $27,851M derived from YTD facts and matched to the Slide 11 chart labels; free cash flow ($9,065M) = operating cash flow $42,290M − capex $51,355M, reconciled on Slide 13. Alphabet's Slide 5 "net income available to common stockholders" ($26,170M) is after $298M of preferred dividends, so it is not compared with consolidated `NetIncomeLoss` ($26,468M).

**Real truncated axes found:** Alphabet Slide 9 draws Google Cloud revenue growth of +103% ($15,157M → $30,709M) from a y-axis starting at $15,000M, giving Lie Factor 9.33x. The Slide 11 capex chart has no y-axis labels; the pixel geometry implies a baseline near $21B, so +114% capex growth appears as roughly +970% bar growth (8.46x).

![Alphabet Q3 2026 audit evidence report](docs/images/googl_audit_report_screenshot.png)

XBRL engine coverage tested on **NVDA, AAPL, MSFT, TSLA, JPM, META, GOOGL** across annual 10-K, quarterly 10-Q, derived Q4, YTD-derived cash-flow quarters, restatements and bank-sector rules.

Tesla highlights: Q3-2026 revenue $28,046M, GAAP net income $787M, diluted EPS $0.22 matched to the dollar/cent; operating cash flow $6,263M and capex $4,732M derived from YTD facts; free cash flow $1,531M = OCF − capex; Non-GAAP net income $1,697M and Adjusted EBITDA $3,900M tied out through the Slide 30 reconciliation.

## Quickstart

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
sudo apt-get install -y poppler-utils   # pdftotext / pdftoppm / pdfinfo / pdfimages

cp .env.example .env                    # optionally add NEBIUS_API_KEY

# Regenerate the eight curated deck audits, the stress test and the benchmark scorecard
PYTHONPATH=. python -m filinglens.cli --offline-demo

# Launch the interactive dashboard
PYTHONPATH=. uvicorn filinglens.app:app --host 127.0.0.1 --port 8765
# open http://127.0.0.1:8765
```

### Option A — Nebius Token Factory (serverless)

```bash
export NEBIUS_API_KEY=...              # from Nebius Token Factory
export NEMOTRON_BASE_URL=https://api.studio.nebius.com/v1
export NEMOTRON_MODEL=nvidia/Nemotron-3.5-Super-VL
```

### Option B — Self-hosted vLLM on Nebius AI Cloud (1x RTX PRO 6000 or 1x H200)

```bash
docker compose --profile vllm up -d vllm
export NEMOTRON_BASE_URL=http://localhost:8000/v1
```

### Docker

```bash
docker compose up --build              # dashboard on http://localhost:8765
docker compose --profile vllm up       # + self-hosted Nemotron VLM on GPU
```

## Web app API

| Endpoint | Purpose |
|---|---|
| `GET /` | Dark executive dashboard: pre-loaded audited decks, live ticker & PDF audit runner |
| `GET /api/health` | Status of SEC EDGAR engine, CV geometry engine, and whether Nemotron (NEBIUS_API_KEY / NEMOTRON_BASE_URL) is active |
| `GET /api/decks` | Pre-loaded deck list (NVDA, JPM, TSLA, META, GOOGL, AAPL, MSFT, AMZN, STRESS) with summaries, chart Lie Factors and evidence digests |
| `GET /scorecard` / `GET /api/scorecard` | Eight-deck verified benchmark scorecard (HTML / JSON) |
| `GET /api/reports/{ticker}` | SHA-256 JSON audit report (NVDA, JPM, TSLA, META, GOOGL, AAPL, MSFT, AMZN, STRESS, or latest upload for that ticker) |
| `GET /decks/{ticker}` | Pre-loaded HTML evidence report |
| `POST /api/audit` | Multipart: `ticker`, `mode` (`deterministic` or `nemotron`), optional `file` PDF. Without a PDF, pre-loaded tickers return the curated audit; any other valid SEC ticker returns the live `/api/edgar/{ticker}` snapshot |
| `GET /api/edgar/{ticker}` | Live any-ticker SEC EDGAR XBRL snapshot: latest reported period and core GAAP metrics (revenue, operating income, net income, diluted EPS, operating cash flow, gross margin) with XBRL tag, form, filing date and accession-level SEC filing URL |

## Cloud Deployment (Modal)

Deploy the full FastAPI backend (live any-ticker SEC EDGAR XBRL engine, PDF upload auditor, CV chart Lie Factor inspector, and optional Nemotron VL extraction) to a public HTTPS endpoint on [Modal](https://modal.com):

```bash
pip install modal
modal setup

# Optional: attach Nebius Token Factory or any OpenAI-compatible VLM credentials
modal secret create filinglens-vlm NEBIUS_API_KEY=<your-nebius-key>

# Deploy the ASGI web endpoint (installs poppler-utils + requirements.txt automatically)
modal deploy deploy/modal_app.py
```

Deployed instance: https://mika-ai-entity--filinglens-web.us-east.modal.run/ (CPU-only, scales to zero when idle).

### Multi-Provider VLM Configuration

`nvidia/Nemotron-3.5-Super-VL` on Nebius Token Factory (`https://api.tokenfactory.nebius.com/v1`) is the default primary VLM. To test or run against another OpenAI-compatible vision endpoint (e.g., Groq, OpenRouter, Gemini OpenAI-compatible API, or self-hosted vLLM), set:

```bash
export FILINGLENS_VLM_BASE_URL="https://api.tokenfactory.nebius.com/v1"
export FILINGLENS_VLM_MODEL="nvidia/Nemotron-3.5-Super-VL"
export FILINGLENS_VLM_API_KEY="<your-api-key>"
```

## Tests

```bash
PYTHONPATH=. pytest -v tests/
```

## Bundled sample inputs

The public decks, the slide renders used by the CV audits, and SEC EDGAR XBRL snapshots (NVDA, AAPL, MSFT, AMZN, TSLA, JPM, META, GOOGL) are committed under [`samples/`](samples/). The curated audits and tests use `data/` and `cache/` when present and otherwise fall back to `samples/`, so `--offline-demo` and `pytest` work on a fresh clone without downloading the decks (SEC data is refreshed from `data.sec.gov` when a snapshot is missing). Set `SEC_USER_AGENT` to a descriptive value with a contact email, as SEC EDGAR asks.

## Data sources & attribution

- SEC EDGAR XBRL companyfacts API (`data.sec.gov`) — public data, accessed with a descriptive User-Agent and rate limiting.
- NVIDIA 2026 Non-Deal Roadshow presentation; JPMorgan Chase 4Q25 Earnings Supplement; Tesla Q3 2026 Update (SEC 8-K Exhibit 99.1, accession 0001628280-26-066738); Meta Q3 2026 Earnings Presentation ([Meta IR](https://investor.atmeta.com/financials/)); Alphabet Q3 2026 Earnings Slides ([Alphabet IR](https://abc.xyz/investor/)); Apple FY2026 Q4 Earnings Release (SEC 8-K Exhibit 99.1, accession 0000320193-26-000024); Microsoft FY27 Q1 Earnings Call Slides ([Microsoft IR](https://aka.ms/slidesfy27q1), accession 0001193125-26-436122); Amazon Q3 2026 Webcast Slides ([Amazon IR](https://ir.aboutamazon.com/), accession 0001018724-26-000038). Documents belong to their respective issuers and are used for audit demonstration.

## Demo video

A ≤3-minute demo script and shot list is in [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md).

## Limitations

- Deterministic upload mode needs a PDF text layer; image-only decks require Nemotron VL extraction (or SHA-256 matching to a curated deck).
- CV Lie Factor currently targets vertical bar charts; labelled bar values are taken from the deck/XBRL.
- Not investment advice.

## License

MIT — see [LICENSE](LICENSE).
