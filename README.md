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

scraper = GlosbeScraper(from_lang="en", to_lang="es", max_urls=10, sleep_time=1.0)
data = scraper.run()
print(data)
```

### As a CLI tool

```bash
glosbe-scraper --from en --to es --max-urls 5 --sleep 1.0 --output results.json
```

## Project status

This is an early-stage project. The core modules (`parse_sitemap.py`, `collect_data.py`, `glosbe-scraper.py`) are being implemented one commit at a time. See `prompt.md` for the implementation plan.

## Rate limits & robots.txt

Be respectful of glosbe's servers. The scraper uses configurable sleeps between requests and honors glosbe's `robots.txt`. `examples/` is gitignored — do not commit downloaded sitemaps or scraped output.
