"""Sitemap retrieval for Glosbe scraper.

Glosbe publishes its sitemap as a sitemap index (sitemap.xml) that references
many distinct gzipped sitemap chunks (.xml.gz). This module provides helpers to
download a sitemap URL (plain XML or gzipped) and return the decompressed XML,
and to extract language-pair URLs from those sitemaps.
"""

import gzip
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

import requests

SITEMAP_INDEX_URL = "https://glosbe.com/sitemap.xml"

# Sitemap namespace used by glosbe (http://www.sitemaps.org/schemas/sitemap/0.9).
_SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
_NS = {"s": _SITEMAP_NS}

# Polite User-Agent identifying the tool, as expected by glosbe's robots.txt.
USER_AGENT = "glosbe-scraper/0.1.0 (temporary stopgap until the Glosbe API is restored)"

REQUEST_TIMEOUT = 30  # seconds
MAX_CHUNK_WORKERS = 8  # concurrent chunk downloads


class SitemapError(Exception):
    """Raised when a sitemap cannot be retrieved or decompressed."""


def retrieve_sitemap(url):
    """Download a sitemap URL and return the decompressed XML text.

    Handles both plain XML responses and gzipped responses (detected via
    gzip magic bytes 0x1f 0x8b rather than the Content-Encoding header, since
    requests already auto-decompresses Content-Encoding: gzip responses).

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


def _loc_urls(xml_text):
    """Yield the <loc> URL strings from a sitemap XML document."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SitemapError(f"Failed to parse sitemap XML: {exc}") from exc
    for loc in root.findall(".//s:loc", _NS):
        text = (loc.text or "").strip()
        if text:
            yield text


def retrieve_relevant_urls(url, from_lang, to_lang, max_urls,
                           max_workers=MAX_CHUNK_WORKERS,
                           chunk_search_range=None):
    """Parse the sitemap index and return language-pair URLs.

    Downloads ``sitemap.xml``, collects the ``.xml.gz`` chunk URLs it
    references, downloads chunks in batches concurrently (up to
    ``max_workers`` at a time), and extracts ``<loc>`` URLs matching
    ``glosbe.com/{from_lang}/{to_lang}/.*``. Results are deduplicated and the
    search stops once ``max_urls`` URLs have been collected.

    A single bad chunk is skipped (logged to stderr) rather than aborting
    the whole run.

    Args:
        url (str): The sitemap index URL (e.g. https://glosbe.com/sitemap.xml).
        from_lang (str): Source language code (e.g. ``"en"``).
        to_lang (str): Target language code (e.g. ``"es"``).
        max_urls (int): Maximum number of URLs to return.
        max_workers (int): Number of chunks to download concurrently.
            Defaults to :data:`MAX_CHUNK_WORKERS` (8). Lower this if you're
            getting rate-limited by glosbe; raise it to speed discovery up.
        chunk_search_range (tuple[int, int] | None): Optional
            ``(start, end)`` chunk index range to search. Only chunks whose
            embedded index (e.g. ``body_2160`` in
            ``sitemap-glosbe.com-body_2160.xml.gz``) falls within
            ``[start, end)`` will be downloaded. If ``None``, all chunks are
            searched. Useful for resuming or testing on a small slice.

    Returns:
        list[str]: Up to ``max_urls`` matching URL strings.
    """
    if max_urls <= 0:
        return []

    from_escaped = re.escape(from_lang)
    to_escaped = re.escape(to_lang)
    pattern = re.compile(
        r"^https://glosbe.com/{}/{}/.*$".format(from_escaped, to_escaped)
    )

    collected = []
    seen = set()
    lock = Lock()

    try:
        index_xml = retrieve_sitemap(url)
    except SitemapError as exc:
        print(f"Warning: could not retrieve sitemap index {url!r}: {exc}")
        return collected

    all_chunk_urls = [
        loc for loc in _loc_urls(index_xml) if loc.lower().endswith(".xml.gz")
    ]

    # Filter chunks by search range if specified.
    chunk_urls = all_chunk_urls
    if chunk_search_range is not None:
        start, end = chunk_search_range

        def _chunk_index(chunk_url):
            """Extract the numeric index from a chunk URL."""
            name = chunk_url.rsplit("/", 1)[-1]
            digits = "".join(c for c in name if c.isdigit())
            return int(digits) if digits else -1

        chunk_urls = [
            u for u in all_chunk_urls
            if start <= _chunk_index(u) < end
        ]
        print(f"Filtered to {len(chunk_urls)} chunks in range "
              f"[{start}, {end}) of {len(all_chunk_urls)} total.")

    print(f"Scanning {len(chunk_urls)} chunks for "
          f"{from_lang}->{to_lang} URLs (max {max_urls}, "
          f"{max_workers} concurrent downloads)...")

    def _scan_chunk(chunk_url):
        """Download one chunk and return matching URLs."""
        try:
            chunk_xml = retrieve_sitemap(chunk_url)
        except SitemapError as exc:
            print(f"Warning: skipping chunk {chunk_url!r}: {exc}")
            return []
        matches = [
            loc for loc in _loc_urls(chunk_xml)
            if pattern.match(loc)
        ]
        return matches

    executor = ThreadPoolExecutor(max_workers=max_workers)
    chunk_iter = iter(chunk_urls)
    pending = {}  # future -> chunk_url

    def submit_batch(target_count):
        """Submit chunks until we have ``target_count`` in-flight."""
        while len(pending) < target_count:
            try:
                chunk_url = next(chunk_iter)
            except StopIteration:
                return False
            fut = executor.submit(_scan_chunk, chunk_url)
            pending[fut] = chunk_url
        return True

    submit_batch(max_workers * 2)

    try:
        while pending:
            # Wait for any one in-flight chunk to complete.
            done_iter = as_completed(list(pending.keys()))
            fut = next(done_iter)
            chunk_url = pending.pop(fut)

            try:
                matches = fut.result()
            except Exception as exc:  # pragma: no cover - defensive
                print(f"Warning: chunk {chunk_url!r} errored: {exc}")
                matches = []

            with lock:
                for m in matches:
                    if m not in seen:
                        seen.add(m)
                        collected.append(m)
                        if len(collected) >= max_urls:
                            break

            print(f"  ...{len(collected)} URLs found "
                  f"(chunk {chunk_url.split('/')[-1]})")

            if len(collected) >= max_urls:
                break

            # Refill the pipeline.
            submit_batch(max_workers * 2)

    except KeyboardInterrupt:
        print("\nInterrupted — cancelling pending chunk downloads...")
        for fut in list(pending.keys()):
            fut.cancel()
        raise

    finally:
        # Don't wait for in-flight threads on early exit or interrupt.
        executor.shutdown(wait=False, cancel_futures=True)

    print(f"Discovery complete: {len(collected)} URLs found.")
    return collected
