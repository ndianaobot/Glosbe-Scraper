"""Shared test fixtures for glosbe-scraper tests."""

import pytest

import parse_sitemap as ps


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Reset the rate limiter before each test to avoid test-to-test delays."""
    ps._rate_limiter._last_request_time.clear()
    ps._rate_limiter.min_interval = 1.0  # MIN_REQUEST_INTERVAL


@pytest.fixture
def sample_sitemap_index():
    """A minimal sitemap index XML with two .gz chunks."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://glosbe.com/sitemap-glosbe.com-body_0000.xml.gz</loc></sitemap>
  <sitemap><loc>https://glosbe.com/sitemap-glosbe.com-body_0001.xml.gz</loc></sitemap>
  <sitemap><loc>https://glosbe.com/sitemap-glosbe.com-body_0002.xml.gz</loc></sitemap>
</sitemapindex>"""


@pytest.fixture
def sample_sitemap_chunk_en_es():
    """A sitemap chunk with en/es word URLs."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://glosbe.com/en/es/hello</loc></url>
  <url><loc>https://glosbe.com/en/es/world</loc></url>
  <url><loc>https://glosbe.com/en/fr/bonjour</loc></url>
</urlset>"""


@pytest.fixture
def sample_sitemap_chunk_en_es_only():
    """A sitemap chunk with only en/es URLs."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://glosbe.com/en/es/hello</loc></url>
  <url><loc>https://glosbe.com/en/es/world</loc></url>
</urlset>"""


@pytest.fixture
def malformed_chunk_xml():
    """Malformed XML that should be skipped gracefully."""
    return "this is not valid xml"


@pytest.fixture
def sample_word_page_html():
    """A realistic Glosbe word page HTML snippet for en/es 'hello'."""
    return """<!DOCTYPE html><html><head><title>hello in Spanish</title></head><body>
<div class="translation__definition">
  <span>greeting</span>
  <span class="text-xs text-tertiary-600 px-1"> [..]</span>
</div>
<h1 class="translation__item__pharse" lang="es">hola</h1>
<div class="mt-1 w-full flex text-gray-900 text-sm py-1 px-2 dir-aware-border-start-2 border-gray-300 translation__example">
  <p class="w-1/2 dir-aware-pr-1">
    I said <strong>hello</strong> to Debby but she totally ignored me.
  </p>
  <p class="w-1/2 px-1 ml-2" lang="es">
    Le dije <strong>hola</strong> a Debby, pero me ignoró totalmente.
  </p>
</div>
<div class="mt-1 w-full flex text-gray-900 text-sm py-1 px-2 dir-aware-border-start-2 border-gray-300 translation__example">
  <p class="w-1/2 dir-aware-pr-1">
    But Green Arrow wanted me to say hello .
  </p>
  <p class="w-1/2 px-1 ml-2" lang="es">
    Pero Flecha Verde me pidió para darte un ¡ Aló !
  </p>
</div>
</body></html>"""


@pytest.fixture
def empty_word_page_html():
    """A Glosbe word page with no translations."""
    return """<!DOCTYPE html><html><head><title>xyzzy in Spanish</title></head><body>
<p>No translation found.</p>
</body></html>"""
