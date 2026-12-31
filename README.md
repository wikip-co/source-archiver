# source-archiver

[Published guide](https://wikip-co.github.io/source-archiver/) · [Component guide](lat.md/lat.md) · [Research handbook](https://wikip-co.github.io/wikip-research-project/)

[Architecture, commands, modules and behavior diagrams](docs/diagrams/README.md)

Standalone CLI and Python library for preserving faithful, content-addressed archival copies of web and academic sources (PDF, raw HTML, or clean PNG screenshots) with SSRF protection, anti-bot challenge detection, and optional Proton Drive upload.

## Features

- **Zero runtime dependencies for core PDF/HTML archival** (100% Python 3.12 stdlib).
- **Optional Playwright Chromium extra (`[browser]`)** for searchable `chromium_pdf` rendering and clean PNG `screenshot` capture (with cookie/modal overlay removal and Playwright request-level SSRF route blocking).
- **Multi-tier capture ladder**:
  1. `local_copy` — verbatim local file copy + SHA-256 manifest
  2. `native_pdf` — declarative publisher PDF URL rules (PMC, arXiv, bioRxiv/medRxiv, MDPI, Frontiers, Nature, SpringerLink, BMC) + `<meta name="citation_pdf_url">` discovery
  3. `unpaywall_pdf` — Unpaywall API v2 open-access PDF discovery (when `--doi` and email are provided)
  4. `chromium_pdf` — headless Chromium `page.pdf()` via Playwright
  5. `http_raw` — safe raw HTML/PDF fallback with anti-bot challenge rejection
- **Clean PNG screenshots**: `source-archiver screenshot <url>` captures viewport or `--full-page` PNG archives with overlay cleanup, SSRF route guards, and challenge checks.
- **Proton Drive storage backend**: Uploads archived files via the `proton-drive` CLI and mints/reads public viewer share URLs.

## Installation

```bash
# Core install (zero third-party runtime dependencies)
uv sync

# With Playwright Chromium support for chromium_pdf and screenshot
uv sync --extra browser
uv run playwright install chromium

# With dev + benchmark tools
uv sync --group dev
```

## Configuration

Set via CLI flags, environment variables, `.env` in the current working directory, or `--env-file`:

```bash
export SOURCE_ARCHIVER_OUTPUT_DIR="./archives"
export UNPAYWALL_EMAIL="you@example.com"
export PROTON_DRIVE_CLI="/path/to/proton-drive"
export PROTON_DRIVE_REMOTE_ROOT="/my-files/research-archives"
```

## CLI Usage

All subcommands emit structured JSON (`{"ok": true, "result": ...}` to stdout; `{"ok": false, "code": "...", "error": "..."}` to stderr).

### Capture a source URL or local file

```bash
source-archiver capture "https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/" \
  --doi "10.1000/example" \
  --output-dir ./archives \
  --upload-proton \
  --proton-root /my-files/research-archives \
  --proton-subdir 2026
```

### Capture a webpage PNG screenshot

```bash
source-archiver screenshot "https://example.org/article" \
  --full-page \
  --viewport 1440x900 \
  --output-dir ./archives
```

### Upload an existing archive to Proton Drive

```bash
source-archiver upload ./archives/2026/12/paper.pdf \
  --backend proton \
  --proton-root /my-files/research-archives \
  --proton-subdir papers
```

### Dry-run PDF URL discovery

```bash
source-archiver discover-pdf "https://arxiv.org/abs/2301.00001" --doi "10.48550/arXiv.2301.00001" --unpaywall
```

## Tests & Benchmarks

```bash
# Run offline unit tests
uv run pytest -v

# Run offline micro-benchmarks
uv run python benchmarks/bench_offline.py

# Run opt-in live multi-tier benchmark against open-access manifest
uv run python benchmarks/bench_live.py --live --output-json out/bench-live.json --output-md out/bench-live.md
```

## License

MIT

### Research evidence verification

Run `source-archiver verify /path/to/metadata.json --text-out /new/path/article.txt` to rehash and inspect a PDF, HTML capture or NCBI BioC JSON file. PDF extraction uses Poppler's `pdftotext`. Verification rejects interstitials, insufficient text and identity mismatches. Treat the reported coverage as a heuristic. Reviewing a figure, supplemental file or numerical discrepancy still requires the original source. The output path must be fresh.

## Verified research copies

Use the optional capture tiers `pmc_bioc,europe_pmc` with a canonical PMC article URL, DOI and title. Both routes require matching document identifiers. The latter preserves the original JATS XML. Verification extracts the title, abstract and article body without the reference list. A matching identifier alone cannot establish full coverage. Check the result of `source-archiver verify`.

For an approved public PDF, `upload FILE --share-verified-pdf SHA256 --proton-root /my-files/wikip-co/research` is a **public write**. Use the reviewed archive digest. This path stages a local snapshot, uploads under its digest without overwriting, downloads it to a private temporary directory and compares its SHA-256. It reuses an existing viewer link or requests one and checks the resulting role and URL. Failure after upload can leave a remote file. Check status before retrying. Never log SDK output or viewer fragments outside the private receipt.

The root folder must already exist. The CLI is resolved from configuration, PATH or the local Proton SDK release build. Authentication stays in that CLI. For pipeline use, prefer the coordinator's reviewed publication path, which also validates the content diff. The ordinary upload command and capture upload flag retain their original behavior.
