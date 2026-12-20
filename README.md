# FilingLens — Multimodal SEC EDGAR Auditor for Investor Decks

[![CI](https://github.com/mika-ai-entity/filinglens/actions/workflows/ci.yml/badge.svg)](https://github.com/mika-ai-entity/filinglens/actions/workflows/ci.yml)

**Nebius AI Builder Hackathon entry** · MIT License · Built with `nvidia/Nemotron-3.5-Super-VL`

FilingLens audits investor presentations (earnings decks, roadshow slides, financial supplements) claim by claim against **live SEC EDGAR XBRL**, checks **GAAP-to-Non-GAAP (SEC Regulation G) reconciliation across slides**, and measures **chart honesty with deterministic computer-vision geometry (Tufte's Lie Factor)**. Every audit produces a side-by-side visual evidence report and a content-addressed **SHA-256 JSON evidence digest** with clickable SEC filing links.

---

## Screenshots

**Interactive dashboard** — pre-loaded audited decks, live ticker and PDF audit runner, embedded evidence report:

![FilingLens dashboard](docs/images/webapp_screenshot.png)

**NVIDIA audit evidence report** — claim-by-claim SEC EDGAR XBRL verdicts with accession links, annotated CV chart overlays, and the SHA-256 evidence digest:

![NVIDIA audit evidence report](docs/images/nvda_audit_report_screenshot.png)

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

## Verified live benchmark (real public decks, live SEC EDGAR, 20 Dec 2026)

| Deck | Sector | Claims | GAAP verified | Non-GAAP reconciled | Discrepancies | CV Lie Factor |
|---|---|---|---|---|---|---|
| NVIDIA Non-Deal Roadshow, Sept 2026 (152 images) | Semiconductors | 7 | 6 | 1 | 0 | Slide 6 buybacks **1.05x** (honest); truncated-axis stress test **22.20x** (alert) |
| JPMorgan Chase 4Q25 Earnings Supplement (57 images) | Bank | 6 | 4 (+1 sector N/A) | 1 (Managed revenue, Slide 8 FTE bridge +$969M) | 0 | — |
| Tesla Q3 2026 Update, 8-K Ex. 99.1 (33 slides) | Automotive/Energy | 19 | 14 | 5 (Non-GAAP net income, FCF, Adjusted EBITDA) | 0 | Slide 23 vehicle deliveries **1.00x** (honest) |

XBRL engine coverage tested on **NVDA, AAPL, MSFT, TSLA, JPM** across annual 10-K, quarterly 10-Q, derived Q4, YTD-derived cash-flow quarters, restatements and bank-sector rules.

Tesla highlights: Q3-2026 revenue $28,046M, GAAP net income $787M, diluted EPS $0.22 matched to the dollar/cent; operating cash flow $6,263M and capex $4,732M derived from YTD facts; free cash flow $1,531M = OCF − capex; Non-GAAP net income $1,697M and Adjusted EBITDA $3,900M tied out through the Slide 30 reconciliation.

## Quickstart

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
sudo apt-get install -y poppler-utils   # pdftotext / pdftoppm / pdfinfo / pdfimages

cp .env.example .env                    # optionally add NEBIUS_API_KEY

# Regenerate the three curated deck audits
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
| `GET /api/decks` | Pre-loaded deck list with summaries and evidence digests |
| `GET /api/reports/{ticker}` | SHA-256 JSON audit report (NVDA, JPM, TSLA, or latest upload for that ticker) |
| `GET /decks/{ticker}` | Pre-loaded HTML evidence report |
| `POST /api/audit` | Multipart: `ticker`, `mode` (`deterministic` or `nemotron`), optional `file` PDF |

## Tests

```bash
PYTHONPATH=. pytest -v tests/
```

## Bundled sample inputs

The three public decks, the slide renders used by the CV audits, and SEC EDGAR XBRL snapshots (NVDA, AAPL, MSFT, TSLA, JPM) are committed under [`samples/`](samples/). The curated audits and tests use `data/` and `cache/` when present and otherwise fall back to `samples/`, so `--offline-demo` and `pytest` work on a fresh clone without downloading the decks (SEC data is refreshed from `data.sec.gov` when a snapshot is missing). Set `SEC_USER_AGENT` to a descriptive value with a contact email, as SEC EDGAR asks.

## Data sources & attribution

- SEC EDGAR XBRL companyfacts API (`data.sec.gov`) — public data, accessed with a descriptive User-Agent and rate limiting.
- NVIDIA 2026 Non-Deal Roadshow presentation; JPMorgan Chase 4Q25 Earnings Supplement; Tesla Q3 2026 Update (SEC 8-K Exhibit 99.1, accession 0001628280-26-066738). Documents belong to their respective issuers and are used for audit demonstration.

## Limitations

- Deterministic upload mode needs a PDF text layer; image-only decks require Nemotron VL extraction (or SHA-256 matching to a curated deck).
- CV Lie Factor currently targets vertical bar charts; labelled bar values are taken from the deck/XBRL.
- Not investment advice.

## License

MIT — see [LICENSE](LICENSE).
