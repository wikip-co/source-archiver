# source-archiver

[Published guide](https://wikip-co.github.io/source-archiver/) · [Component guide](lat.md/lat.md) · [Research handbook](https://wikip-co.github.io/wikip-research-project/)

[Architecture, commands, modules and behavior diagrams](docs/diagrams/README.md)

Standalone CLI and Python library for preserving content-addressed archival copies of web and academic sources (PDF, HTML, JATS XML, BioC JSON, or clean PNG screenshots) with SSRF protection, challenge detection, independent verification, and optional Proton Drive upload.

## At a Glance

- **Inputs**: Source URL or local file (`capture`), web page URL (`screenshot`), URL + optional DOI (`discover-pdf`), saved `metadata.json` (`verify`), or local archive file (`upload`).
- **Pipeline**: Normalize DOI/PMC IDs and check public-URL safety → run capture tier ladder into a collision-safe archive directory (`<timestamp>-<slug>-<8-hex>`) → bind SHA-256 + `metadata.json` → independently verify bytes, extracted text, challenges, and coverage → optionally upload and verify on Proton Drive.
- **Outputs**: Immutable local archive bytes + `metadata.json`, structured JSON CLI responses (`{"ok": true, "result": ...}` / `{"ok": false, "code": "...", "error": "..."}`), and optional verified viewer share URL.
- **Safety stops**: Blocks private/loopback URLs (including Playwright route guards), rejects challenge/interstitial pages across HTML, Markdown, PDF, BioC JSON, and `.abstract` snapshots, refuses to overwrite `--text-out`, and emits structured `SourceNotFoundError` / `CaptureError` / `StorageError` codes instead of raw tracebacks.

## Features

- **Zero runtime dependencies for core archival**: 100% Python 3.12 stdlib for PDF/HTML/XML/JSON archival; Poppler `pdftotext` is used during PDF `verify`.
- **Optional Playwright Chromium extra (`[browser]`)**: Searchable `chromium_pdf` rendering and clean PNG `screenshot` capture with cookie/modal overlay cleanup and Playwright request-level SSRF route blocking.
- **Multi-tier capture ladder**:
  1. `local_copy` — verbatim local file copy + SHA-256 manifest
  2. `native_pdf` — declarative publisher PDF URL rules with exact/suffix host matching (PMC, arXiv, bioRxiv/medRxiv, MDPI, Frontiers, Nature, SpringerLink, BMC) + `<meta name="citation_pdf_url">` discovery
  3. `unpaywall_pdf` — Unpaywall API v2 open-access PDF discovery (when `--doi` and email are provided)
  4. `chromium_pdf` — headless Chromium `page.pdf()` via Playwright (promoted to first position for PMC URLs when `prefer_chromium_for_pmc` is enabled, even if `http_raw` is omitted)
  5. `http_raw` — safe raw HTML/PDF fallback with anti-bot challenge rejection
  - Optional repository tiers: `pmc_bioc` and `europe_pmc` (JATS XML) with canonical DOI and `PMC<digits>` identity checks.
- **Collision-safe archive directories**: `_create_archive_dir()` allocates `<YYYY>/<MM>/<timestamp>-<slug>-<8-hex>` with atomic `mkdir(exist_ok=False)`, preventing 1-second concurrent capture collisions.
- **Canonical DOI & PMC ID normalization**: `normalize_doi()` strips `doi:`/`doi.org/` prefixes, queries/fragments, trailing publisher segments (`/full`, `/abstract`, `/pdf`, `/epdf`, `/html`, `/xml`, etc.), file extensions (`.pdf`, `.full`, `.html`, `.xml`), and unbalanced punctuation while preserving balanced parentheses; `jats.py` and BioC capture normalize numeric PMC IDs to `PMC<digits>`.
- **Independent verification (`verify`)**:
  - Re-hashes bytes against `metadata.json`, handles extensions case-insensitively (`.pdf`, `.html`, `.htm`, `.md`, `.json`, `.xml`, `.abstract`), and raises structured `SourceNotFoundError` / `CaptureError` on missing, unreadable, or corrupt files.
  - Preserves block-level newlines during HTML text extraction (`VisibleText`) while skipping `<script>`, `<style>`, `<noscript>`, and `<svg>` so downstream classifiers can locate `References`/`Bibliography` cutoffs.
  - Runs challenge-marker checks on extracted PDF text and BioC JSON passages as well as HTML, Markdown, and `.abstract` files.
- **Hardened Proton Drive storage**: Uploads via `proton-drive`, validates `create-folder` return codes (failing on any non-zero exit other than `"already exists"`), and converts `subprocess.TimeoutExpired` / `OSError` across folder, upload, download, and sharing calls into structured `StorageError`.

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

### Verify a saved capture

```bash
source-archiver verify ./archives/2026/12/20261231T120000Z-paper-a1b2c3d4/metadata.json \
  --text-out ./private/article.txt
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

## Verified Research Copies & Sharing

### Evidence verification (`verify`)

- Re-hashes the archived file and inspects PDF (`pdftotext`), HTML (with block-level newlines preserved), Markdown, NCBI BioC JSON, Europe PMC JATS XML, or `.abstract` snapshots using case-insensitive extensions.
- Rejects checksum mismatches, anti-bot interstitials (including inside PDF and BioC JSON extractions), insufficient text, and title/DOI identity mismatches.
- Missing files raise `SourceNotFoundError` (`source_not_found`); malformed metadata, corrupt JSON/PDF, or existing `--text-out` paths raise `CaptureError` (`capture_error`).
- Treat reported coverage (`full` vs `abstract_or_partial` vs `abstract`) as a heuristic; figures, supplements, and numerical discrepancies still require checking the original source.

### Repository capture tiers (`pmc_bioc`, `europe_pmc`)

- Use `pmc_bioc,europe_pmc` with a canonical PMC URL, DOI, and title; both normalize DOIs and `PMC<digits>` IDs and require exact identity agreement.
- `europe_pmc` preserves the original JATS XML; `verify` extracts the title, abstract, and body without the reference list.
- Always run `source-archiver verify` afterward — matching IDs alone do not prove full coverage.

### Verified public PDF sharing (`--share-verified-pdf`)

- `upload FILE --share-verified-pdf SHA256 --proton-root /my-files/wikip-co/research` is a **public write**.
- Stages a local snapshot, uploads under its digest without overwriting, downloads it to a private temp directory to confirm SHA-256 readback, and reuses or creates a viewer link while verifying role and URL.
- The root folder must already exist; `create-folder` fails closed on non-`"already exists"` errors, and subprocess timeouts raise `StorageError`.
- Failure after upload can leave a remote file — check status before retrying, and never log SDK output or viewer fragments outside private receipts.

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
