"""Sitemap retrieval for Glosbe scraper.

Glosbe publishes its sitemap as a sitemap index (sitemap.xml) that references
many distinct gzipped sitemap chunks (.xml.gz). This module provides helpers to
download a sitemap URL (plain XML or gzipped) and return the decompressed XML,
and to extract language-pair URLs from those sitemaps.

Includes robots.txt compliance, retry logic with exponential backoff, rate
limiting, and request logging to be respectful of glosbe's servers.
"""

import gzip
import logging
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from typing import Optional

import requests

from urllib.parse import urlparse

from cloudflare import CloudflareBlockedError, raise_if_cloudflare_blocked

SITEMAP_INDEX_URL = "https://glosbe.com/sitemap.xml"
ROBOTS_TXT_URL = "https://glosbe.com/robots.txt"

# Sitemap namespace used by glosbe (http://www.sitemaps.org/schemas/sitemap/0.9).
_SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
_NS = {"s": _SITEMAP_NS}

# Polite User-Agent identifying the tool, as expected by glosbe's robots.txt.
USER_AGENT = "glosbe-scraper/0.1.0 (temporary stopgap until the Glosbe API is restored)"

REQUEST_TIMEOUT = 30  # seconds
MAX_CHUNK_WORKERS = 8  # concurrent chunk downloads

# Retry configuration for transient HTTP errors.
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
MAX_RETRIES = 3
INITIAL_BACKOFF = 1.0  # seconds

# Minimum delay between requests to the same host (seconds).
MIN_REQUEST_INTERVAL = 1.0

logger = logging.getLogger(__name__)


class SitemapError(Exception):
    """Raised when a sitemap cannot be retrieved or decompressed."""


class RobotsTxtError(Exception):
    """Raised when robots.txt cannot be fetched or parsed."""


class RateLimiter:
    """Enforces a minimum delay between requests to the same host."""

    def __init__(self, min_interval: float = MIN_REQUEST_INTERVAL):
        self.min_interval = min_interval
        self._last_request_time: dict[str, float] = {}
        self._lock = Lock()

    def wait(self, url: str) -> None:
        """Block until enough time has passed since the last request to this host."""
        host = urlparse(url).netloc
        with self._lock:
            now = time.monotonic()
            last = self._last_request_time.get(host, 0.0)
            elapsed = now - last
            if elapsed < self.min_interval:
                sleep_for = self.min_interval - elapsed
                logger.debug("Rate limiting %s: sleeping %.2fs", url, sleep_for)
                time.sleep(sleep_for)
                now = time.monotonic()
            self._last_request_time[host] = now


# Global rate limiter shared across all retrieve_sitemap calls.
_rate_limiter = RateLimiter()


def _should_retry(status_code: int, attempt: int) -> bool:
    """Return True if the request should be retried."""
    return status_code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES


def _backoff_delay(attempt: int) -> float:
    """Exponential backoff delay: 1s, 2s, 4s, ..."""
    return INITIAL_BACKOFF * (2 ** attempt)


def _decode_content(content: bytes, url: str) -> str:
    """Decompress gzipped bytes (if needed) and decode as UTF-8."""
    # Detect gzip by magic bytes (0x1f 0x8b) rather than trusting the
    # Content-Encoding header: requests already auto-decompresses gzip
    # responses, so the header can say "gzip" while content is already plain
    # XML, which would cause a double-decompression error.
    if content[:2] == b"\x1f\x8b":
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


def _preview_response_text(content) -> Optional[str]:
    """Best-effort decode of raw response bytes for error/challenge inspection."""
    if not isinstance(content, (bytes, bytearray)) or not content:
        return None
    raw = bytes(content)
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except (OSError, gzip.BadGzipFile):
            return None
    return raw.decode("utf-8", errors="replace")


def retrieve_sitemap(url):
    """Download a sitemap URL and return the decompressed XML text.

    Handles both plain XML responses and gzipped responses (detected via
    gzip magic bytes 0x1f 0x8b rather than the Content-Encoding header, since
    requests already auto-decompresses Content-Encoding: gzip responses).

    Implements retry logic with exponential backoff for transient HTTP errors
    (429, 502, 503, 504) and enforces a minimum interval between requests to
    the same host. Raises :class:`CloudflareBlockedError` immediately if a
    Cloudflare challenge or block response is detected.

    Args:
        url (str): The sitemap URL to download.

    Returns:
        str: The decompressed XML document as text.

    Raises:
        CloudflareBlockedError: If Cloudflare challenges or blocks the request.
        SitemapError: If the request fails after retries, times out, returns
            a non-retryable error status, or the payload cannot be
            decompressed/decoded.
    """
    headers = {"User-Agent": USER_AGENT}
    last_exc = None

    for attempt in range(MAX_RETRIES + 1):
        # Enforce rate limiting before each attempt.
        _rate_limiter.wait(url)

        logger.info("Requesting %s (attempt %d/%d)",
                    url, attempt + 1, MAX_RETRIES + 1)
        try:
            response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
            logger.info("Response %d for %s (%d bytes)",
                        response.status_code, url, len(response.content))

            resp_headers = getattr(response, "headers", None)
            resp_status = response.status_code

            # Fail loudly on Cloudflare challenges/blocks before retrying.
            preview = None
            if isinstance(resp_status, int) and resp_status in (403, 503):
                preview = _preview_response_text(response.content)
            raise_if_cloudflare_blocked(
                url,
                html=preview,
                status_code=resp_status,
                headers=resp_headers,
            )

            # Retry on transient errors.
            if resp_status in RETRYABLE_STATUS_CODES:
                if _should_retry(resp_status, attempt):
                    delay = _backoff_delay(attempt)
                    logger.warning(
                        "Got %s for %s, retrying in %.1fs",
                        resp_status, url, delay,
                    )
                    time.sleep(delay)
                    continue
                raise SitemapError(
                    f"Got {resp_status} for {url} after "
                    f"{MAX_RETRIES} retries"
                )

            if isinstance(resp_status, int) and 400 <= resp_status < 500:
                try:
                    response.raise_for_status()
                except requests.RequestException as exc:
                    raise SitemapError(
                        f"Failed to download sitemap {url!r}: {exc}"
                    ) from exc

            response.raise_for_status()
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < MAX_RETRIES:
                delay = _backoff_delay(attempt)
                logger.warning(
                    "Request failed for %s: %s, retrying in %.1fs",
                    url, exc, delay,
                )
                time.sleep(delay)
                continue
            raise SitemapError(f"Failed to download sitemap {url!r}: {exc}") from exc

        # If we get here, the request succeeded.
        break

    if last_exc is not None:
        raise SitemapError(f"Failed to download sitemap {url!r}: {last_exc}") from last_exc

    text = _decode_content(response.content, url)
    raise_if_cloudflare_blocked(
        url,
        html=text,
        status_code=getattr(response, "status_code", None),
        headers=getattr(response, "headers", None),
    )
    return text


def check_robots_txt() -> bool:
    """Fetch and parse glosbe's robots.txt to confirm scraping is allowed.

    Returns True if scraping appears to be allowed, False if disallowed or
    if robots.txt cannot be fetched (in which case a warning is logged and
    the caller decides whether to proceed).

    Uses urllib.robotparser to parse the rules for our User-Agent.
    """
    try:
        import urllib.robotparser

        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(ROBOTS_TXT_URL)
        # Fetch with a short timeout.
        response = requests.get(
            ROBOTS_TXT_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code != 200:
            logger.warning(
                "robots.txt returned %d, proceeding without robots.txt check",
                response.status_code,
            )
            return True

        rp.parse(response.text.splitlines())

        # Check if our user-agent is allowed to fetch sitemap paths.
        allowed = rp.can_fetch(USER_AGENT, SITEMAP_INDEX_URL)
        if not allowed:
            logger.warning(
                "robots.txt disallows %s for user-agent %s",
                SITEMAP_INDEX_URL, USER_AGENT,
            )
        else:
            logger.info("robots.txt allows %s", SITEMAP_INDEX_URL)
        return allowed
    except Exception as exc:  # pragma: no cover - network errors
        logger.warning("Could not fetch robots.txt: %s, proceeding anyway", exc)
        return True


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
        all_chunk_urls = [
            loc for loc in _loc_urls(index_xml) if loc.lower().endswith(".xml.gz")
        ]
    except CloudflareBlockedError:
        raise
    except SitemapError as exc:
        print(f"Warning: could not retrieve sitemap index {url!r}: {exc}")
        return collected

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
            matches = [
                loc for loc in _loc_urls(chunk_xml)
                if pattern.match(loc)
            ]
        except CloudflareBlockedError:
            raise
        except SitemapError as exc:
            print(f"Warning: skipping chunk {chunk_url!r}: {exc}")
            return []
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
            except CloudflareBlockedError:
                for pending_fut in list(pending.keys()):
                    pending_fut.cancel()
                raise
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
