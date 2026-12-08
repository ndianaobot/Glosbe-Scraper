"""Cloudflare challenge and block detection helpers.

Detects Cloudflare interstitials, managed JS challenges, and block responses
so the scraper can fail loudly and stop cleanly instead of silently writing
empty translations or hammering a blocked endpoint.
"""

from typing import Mapping, Optional

# Technical markers specific to Cloudflare challenge / block pages.
# Avoid generic words like "moment", "challenge", or "blocked" that can appear
# legitimately on dictionary word pages.
_CLOUDFLARE_HTML_MARKERS = (
    ("<title>Just a moment...</title>", "Cloudflare JS challenge page ('Just a moment...')"),
    ("<title>Attention Required! | Cloudflare</title>", "Cloudflare block page ('Attention Required!')"),
    ("/cdn-cgi/challenge-platform/", "Cloudflare challenge platform script"),
    ("window._cf_chl_opt", "Cloudflare challenge options payload"),
    ("challenges.cloudflare.com", "Cloudflare challenge host"),
    ("cf-browser-verification", "Cloudflare browser verification interstitial"),
    ("cf-error-details", "Cloudflare error details page"),
)


class CloudflareBlockedError(Exception):
    """Raised when Cloudflare challenges or blocks a request."""

    def __init__(self, message: str, url: Optional[str] = None,
                 status_code: Optional[int] = None, reason: Optional[str] = None):
        super().__init__(message)
        self.url = url
        self.status_code = status_code
        self.reason = reason


def _get_header(headers: Optional[Mapping[str, str]], name: str) -> str:
    """Case-insensitive header lookup across dict and Requests headers."""
    if not headers or not hasattr(headers, "items"):
        return ""
    target = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == target and isinstance(value, str):
            return value
    return ""


def detect_cloudflare_block(
    html: Optional[str] = None,
    status_code: Optional[int] = None,
    headers: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    """Return a description if the response looks like a Cloudflare block/challenge.

    Args:
        html: Decoded response body / page HTML, if available.
        status_code: HTTP status code, if available.
        headers: HTTP response headers mapping, if available.

    Returns:
        A human-readable reason string if Cloudflare blocking is detected,
        otherwise ``None``.
    """
    cf_mitigated = _get_header(headers, "cf-mitigated")
    if "challenge" in cf_mitigated.lower():
        return "cf-mitigated: challenge header"

    if isinstance(html, str) and html:
        for marker, description in _CLOUDFLARE_HTML_MARKERS:
            if marker in html:
                return description

    if isinstance(status_code, int) and status_code == 403:
        server = _get_header(headers, "server")
        cf_ray = _get_header(headers, "cf-ray")
        if "cloudflare" in server.lower() or bool(cf_ray):
            return "HTTP 403 from Cloudflare"

    return None


def raise_if_cloudflare_blocked(
    url: str,
    html: Optional[str] = None,
    status_code: Optional[int] = None,
    headers: Optional[Mapping[str, str]] = None,
) -> None:
    """Raise :class:`CloudflareBlockedError` if Cloudflare blocking is detected."""
    reason = detect_cloudflare_block(
        html=html,
        status_code=status_code,
        headers=headers,
    )
    if reason is None:
        return

    status_info = f" (HTTP {status_code})" if isinstance(status_code, int) else ""
    raise CloudflareBlockedError(
        f"Cloudflare blocked/challenged request to {url!r}{status_info}: {reason}. "
        "Try again later, reduce --max-workers, or increase --sleep.",
        url=url,
        status_code=status_code if isinstance(status_code, int) else None,
        reason=reason,
    )
