<h3 align="center"> Archived </h3>

<p align="center">
KTU's website now uses Cloudflare Turnstile, which blocks automated scraping,
so the scraper no longer works.
The repo is archived until further notice and is no longer maintained.
</p>

---

# KTU Model Question Papers Scraper

Downloads and organizes **KTU (APJ Abdul Kalam Technological University) B.Tech model / previous year question papers** (2024 scheme) directly from ktu.edu.in — split into clean, per-subject PDFs ready for exam prep.

## Features

- Scrapes model question papers for every semester and branch under the 2024 scheme
- Splits bundled multi-subject PDFs into one file per subject/course code
- Organized output: `semester → branch → subject code`
- Flexible authentication: browser token acquisition with Cloudflare Turnstile support, session caching (`.token_cache`), and `.env` / CLI token override

## Setup

```bash
uv sync
uv run playwright install chromium
```

## Usage

### 1. Download the raw papers

```bash
uv run scraper/fetch_qps.py
```

Saves bundled PDFs to `scraper/downloads/<semester>/<branch or group>.pdf`.

#### Authentication & Cloudflare Turnstile

The KTU web portal validates API requests using an `x-token` generated via Cloudflare Turnstile:

1. **Automatic / Cached:** The scraper checks `.token_cache` and environment variables first.
2. **Interactive Browser Fallback:** If no valid token is found, a browser window opens (with SSL verification bypassed for KTU's wildcard certificate). Once the Turnstile check completes, the scraper captures the token, caches it in `.token_cache`, and automatically closes the browser.
3. **Manual Token Input:** You can also pass a token directly via CLI or `.env`:
   ```bash
   uv run scraper/fetch_qps.py --token <YOUR_TOKEN>
   ```
   Or set in `.env`:
   ```env
   KTU_X_TOKEN=<YOUR_TOKEN>
   ```
   *(To get a token manually: Open `https://ktu.edu.in` in your browser, press F12 → Network tab, look for any request to `api.ktu.edu.in`, and copy the `x-token` header).*

### 2. Split into per-subject papers

```bash
uv run scraper/split_papers.py
```

Splits each bundle by subject and writes to:

```
scraper/papers/<semester_number>/<branch_name>/<subject_code>/<subject_code> (MOD).pdf
```

e.g.

```
scraper/papers/3/Computer Science and Engineering/PCCST302/PCCST302 (MOD).pdf
```

You can also split a single bundle file directly:

```bash
uv run scraper/split_papers.py --file "scraper/downloads/SEMESTER 1/GROUP A.pdf" --semester 1 --branch "GROUP A"
```

## Running Tests

Run the unit and integration test suite:

```bash
uv run pytest -v
```

## Keywords

KTU question papers, KTU model question papers, KTU previous year question papers, KTU PYQ download, APJ Abdul Kalam Technological University question bank, KTU 2024 scheme exam papers, KTU B.Tech question paper scraper
