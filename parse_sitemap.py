"""Sitemap retrieval for Glosbe scraper.

Glosbe publishes its sitemap as a sitemap index (sitemap.xml) that references
many distinct gzipped sitemap chunks (.xml.gz). This module provides helpers to
download a sitemap URL (plain XML or gzipped) and return the decompressed XML.
"""

import gzip

import requests

SITEMAP_INDEX_URL = "https://glosbe.com/sitemap.xml"

# Polite User-Agent identifying the tool, as expected by glosbe's robots.txt.
USER_AGENT = "glosbe-scraper/0.1.0 (temporary stopgap until the Glosbe API is restored)"

REQUEST_TIMEOUT = 30  # seconds


class SitemapError(Exception):
    """Raised when a sitemap cannot be retrieved or decompressed."""


def retrieve_sitemap(url):
    """Download a sitemap URL and return the decompressed XML text.

    Handles both plain XML responses and gzipped responses (detected via the
    ``Content-Encoding: gzip`` header or a ``.gz`` URL suffix).

    Args:
        url (str): The sitemap URL to download.

    Returns:
        str: The decompressed XML document as text.

    Raises:
        SitemapError: If the request fails, times out, returns an error status,
            or the payload cannot be decompressed/decoded.
    """
    headers = {"User-Agent": USER_AGENT}
    try:
        response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise SitemapError(f"Failed to download sitemap {url!r}: {exc}") from exc

    content = response.content

    # Detect gzip by magic bytes (0x1f 0x8b) rather than trusting the
    # Content-Encoding header: requests already auto-decompresses gzip
    # responses, so the header can say "gzip" while content is already plain
    # XML, which would cause a double-decompression error.
    is_gzipped = content[:2] == b"\x1f\x8b"

    if is_gzipped:
        try:
            content = gzip.decompress(content)
        except (OSError, gzip.BadGzipFile) as exc:
            raise SitemapError(
                f"Failed to decompress gzipped sitemap {url!r}: {exc}"
            ) from exc

    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SitemapError(
            f"Failed to decode sitemap {url!r} as UTF-8: {exc}"
        ) from exc


# retrieve_relevant_urls is implemented in Step 3.
def retrieve_relevant_urls(url, from_lang, to_lang, max_urls):
    """Stub — implemented in Step 3.

    Parse ``sitemap.xml``, download matching ``.gz`` chunks, and extract URLs
    of the form ``glosbe.com/{from}/{to}/.*`` capped at ``max_urls``.
    """
    raise NotImplementedError("retrieve_relevant_urls is implemented in Step 3")
