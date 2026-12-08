# GLOSBE SCRAPER: Python library, CLI tool, and API

Glosbe Scraper is a scraper designed to extract both the meaning of specific words between languages on glosbe, and to scrape entire language pair information for all entries of a language.

This scraper is fully compatible with the ```robots.txt``` listed by the glosbe and should only serve as a temporary option until the Glosbe API is restored. You can check the status of the Glosbe API here: https://glosbe.com/help/api.

## Installation

```bash
pip install -r requirements.txt
```

Or install the package itself:

```bash
pip install .
```

## Usage

### As a library

```python
from glosbe_scraper import GlosbeScraper

scraper = GlosbeScraper(from_lang="en", to_lang="es", max_urls=10, sleep_time=1.0, wait_timeout=80.0)
data = scraper.run()
print(data)
```

### As a CLI tool

```bash
glosbe-scraper --from en --to es --max-urls 5 --sleep 1.0 --output results.json
```

Options:

| Option | Description | Default |
|--------|-------------|---------|
| `--from LANG` | Source language code (e.g. `en`, `es`, `fr`) | required |
| `--to LANG` | Target language code (e.g. `en`, `es`, `fr`) | required |
| `--max-urls N` | Maximum number of word URLs to discover and scrape | no limit |
| `--max-workers N` | Concurrent sitemap chunk downloads during discovery | `8` |
| `--chunk-search-range START:END` | Only search sitemap chunks in index range `[START:END)` | all chunks |
| `--sleep SEC` | Seconds to sleep between word requests | `1.0` |
| `--wait-timeout SEC` | Seconds to wait for page content (or transient Cloudflare checks to clear) before timing out | `80.0` |
| `--browser` | Browser for selenium: `chrome` or `firefox` | `firefox` |
| `--headless` | Run browser headless | enabled |
| `--headed` | Run browser with a visible UI | disabled |
| `--output FILE` | Write results to this JSON file | print to stdout |

Example output (`results.json` for `--from en --to es`):

```json
{
  "hello": {
    "es_meaning": "greeting",
    "examples": [
      {
        "from": "I said hello to Debby but she totally ignored me.",
        "to": "Le dije hola a Debby, pero me ignoró totalmente."
      },
      {
        "from": "But Green Arrow wanted me to say hello .",
        "to": "Pero Flecha Verde me pidió para darte un ¡ Aló !"
      }
    ]
  }
}
```

### Discovery range examples

Search only chunks 2100–2200 (useful for resuming or testing a slice):

```bash
py cli.py --from en --to my --chunk-search-range 2100:2200 --max-urls 5 --output results.json
```

## Project status

This is an early-stage project. Core modules implemented so far:

- `parse_sitemap.py` — sitemap index + `.gz` chunk discovery and URL filtering
- `collect_data.py` — per-word scraping via selenium + beautifulsoup4 (selectors verified against real glosbe pages)
- `cloudflare.py` — Cloudflare challenge/block detection (`CloudflareBlockedError`)
- `glosbe_scraper.py` — coherent library class tying discovery + collection together
- `cli.py` — CLI entry point (`glosbe-scraper` console script)

## Rate limits & robots.txt

Be respectful of glosbe's servers. The scraper uses the following safeguards:

- **Rate limiting**: Minimum 1-second delay between requests to the same host
- **Retries**: Exponential backoff (1s, 2s, 4s) on transient errors (429, 502, 503, 504), up to 3 retries
- **robots.txt**: Fetches and checks `https://glosbe.com/robots.txt` at startup; logs a warning if scraping is disallowed
- **Concurrent discovery**: Sitemap chunks are downloaded in parallel (default 8 workers) but each request is rate-limited
- **Configurable sleep**: `--sleep` controls delay between word scrapes (default 1.0s)
- **Cloudflare block detection**:
  - Sitemap requests (`requests`) fail fast with `CloudflareBlockedError` on Cloudflare `403`/challenge responses instead of retrying or returning empty results.
  - Word-page scraping (Selenium) waits up to `--wait-timeout` seconds (default `80.0`) so transient JS checks (especially in `--headed` mode) can clear; if the timeout expires while still on a Cloudflare challenge or block page, it raises `CloudflareBlockedError`, closes the browser, and exits with status `1` instead of writing empty entries.

> **Note:** Cloudflare may block automated requests to glosbe.com (including from VPNs). If you hit Cloudflare blocks, try `--headed`, adjust `--wait-timeout`, use a smaller `--max-urls`, lower `--max-workers`, or wait and retry later.

`examples/` and `*.json` are gitignored — do not commit downloaded sitemaps or scraped output.
