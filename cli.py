"""Command-line interface for the Glosbe scraper.

Usage:

    glosbe-scraper --from en --to es --max-urls 5 --sleep 1.0 --output results.json
"""

import argparse
import json
import sys

from cloudflare import CloudflareBlockedError
from glosbe_scraper import GlosbeScraper


def build_parser():
    parser = argparse.ArgumentParser(
        prog="glosbe-scraper",
        description="Scrape word meanings and examples from Glosbe between two languages.",
    )
    parser.add_argument(
        "--from",
        dest="from_lang",
        required=True,
        help="Source language code (e.g. en, es, fr).",
    )
    parser.add_argument(
        "--to",
        dest="to_lang",
        required=True,
        help="Target language code (e.g. en, es, fr).",
    )
    parser.add_argument(
        "--max-urls",
        type=int,
        default=None,
        help="Maximum number of word URLs to discover and scrape.",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=8,
        help="Concurrent sitemap chunk downloads during discovery "
             "(default: 8). Lower if rate-limited; raise to speed up.",
    )
    parser.add_argument(
        "--chunk-search-range",
        type=_parse_range,
        default=None,
        help="Only search sitemap chunks whose embedded index falls within "
             "[start:end). Format: START:END (e.g. 2100:2200). "
             "If omitted, all chunks are searched.",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=1.0,
        help="Seconds to sleep between word requests (default: 1.0).",
    )
    parser.add_argument(
        "--wait-timeout",
        type=float,
        default=10.0,
        help="Seconds to wait for page content (or transient Cloudflare checks "
             "to clear) before timing out (default: 10.0).",
    )
    parser.add_argument(
        "--browser",
        choices=["chrome", "firefox"],
        default="firefox",
        help="Browser to use with selenium (default: firefox).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        dest="headless",
        default=True,
        help="Run browser headless (default).",
    )
    parser.add_argument(
        "--headed",
        action="store_false",
        dest="headless",
        help="Run browser with a UI (overrides --headless).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Write results to this JSON file (default: print to stdout).",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.wait_timeout <= 0:
        parser.error("--wait-timeout must be greater than 0")

    scraper = GlosbeScraper(
        from_lang=args.from_lang,
        to_lang=args.to_lang,
        max_urls=args.max_urls,
        sleep_time=args.sleep,
        browser=args.browser,
        headless=args.headless,
        max_workers=args.max_workers,
        chunk_search_range=args.chunk_search_range,
        wait_timeout=args.wait_timeout,
    )

    try:
        data = scraper.run()
    except CloudflareBlockedError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        scraper.close()

    output = json.dumps(data, ensure_ascii=False, indent=2)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output)
            f.write("\n")
        print(f"Wrote {len(data)} words to {args.output}", file=sys.stderr)
    else:
        print(output)

    return 0


def _parse_range(range_str):
    """Parse a ``START:END`` string into a (start, end) tuple of ints.

    Returns None if range_str is None or empty.
    Raises argparse.ArgumentTypeError on bad input.
    """
    if not range_str:
        return None
    parts = range_str.split(":")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(
            f"Invalid chunk-search-range '{range_str}': expected START:END"
        )
    try:
        start = int(parts[0])
        end = int(parts[1])
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"Invalid chunk-search-range '{range_str}': START and END "
            "must be integers"
        )
    if start < 0 or end < 0:
        raise argparse.ArgumentTypeError(
            f"Invalid chunk-search-range '{range_str}': values must be >= 0"
        )
    if start >= end:
        raise argparse.ArgumentTypeError(
            f"Invalid chunk-search-range '{range_str}': start must be < end"
        )
    return (start, end)


if __name__ == "__main__":
    sys.exit(main())
