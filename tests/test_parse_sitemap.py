"""Unit tests for parse_sitemap.py — no network access required."""

from unittest import mock

import pytest

import parse_sitemap as ps


class TestRetrieveSitemap:
    """Tests for retrieve_sitemap — mocked, no network."""

    def test_retrieve_sitemap_returns_plain_xml(self):
        """retrieve_sitemap returns decompressed XML text."""
        with mock.patch("parse_sitemap.requests.get") as mock_get:
            mock_response = mock.Mock()
            mock_response.content = b'<?xml version="1.0"?><sitemapindex></sitemapindex>'
            mock_response.headers = {}
            mock_response.raise_for_status = mock.Mock()
            mock_get.return_value = mock_response

            result = ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

            assert result.startswith("<?xml")
            assert "<sitemapindex>" in result
            mock_get.assert_called_once()

    def test_retrieve_sitemap_decompresses_gzip(self):
        """retrieve_sitemap decompresses gzip magic bytes (0x1f 0x8b)."""
        import gzip

        with mock.patch("parse_sitemap.requests.get") as mock_get:
            xml = b'<?xml version="1.0"?><urlset></urlset>'
            compressed = gzip.compress(xml)
            mock_response = mock.Mock()
            mock_response.content = compressed
            mock_response.headers = {}
            mock_response.raise_for_status = mock.Mock()
            mock_get.return_value = mock_response

            result = ps.retrieve_sitemap(
                "https://glosbe.com/sitemap-glosbe.com-body_0000.xml.gz"
            )

            assert "<urlset>" in result

    def test_retrieve_sitemap_raises_on_http_error(self):
        """retrieve_sitemap raises SitemapError on HTTP errors."""
        with mock.patch("parse_sitemap.requests.get") as mock_get:
            import requests

            mock_get.side_effect = requests.RequestException("404 Not Found")

            with pytest.raises(ps.SitemapError):
                ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")


class TestRetrieveRelevantUrls:
    """Tests for retrieve_relevant_urls — mocked, no network."""

    def test_filters_by_language_pair(self, sample_sitemap_index,
                                      sample_sitemap_chunk_en_es,
                                      sample_sitemap_chunk_en_es_only):
        """Only URLs matching the requested language pair are returned."""
        def fake_retrieve(url):
            if url.endswith("sitemap.xml"):
                return sample_sitemap_index
            if "body_0000" in url:
                return sample_sitemap_chunk_en_es
            if "body_0001" in url:
                return sample_sitemap_chunk_en_es_only
            raise ps.SitemapError("unknown url: " + url)

        with mock.patch("parse_sitemap.retrieve_sitemap", side_effect=fake_retrieve):
            urls = ps.retrieve_relevant_urls(
                "https://glosbe.com/sitemap.xml", "en", "es", max_urls=10
            )

        assert all("glosbe.com/en/es/" in u for u in urls)
        assert not any("glosbe.com/en/fr/" in u for u in urls)
        assert "https://glosbe.com/en/es/hello" in urls
        assert "https://glosbe.com/en/es/world" in urls

    def test_caps_at_max_urls(self, sample_sitemap_index,
                              sample_sitemap_chunk_en_es):
        """Results are capped at max_urls."""
        def fake_retrieve(url):
            if url.endswith("sitemap.xml"):
                return sample_sitemap_index
            return sample_sitemap_chunk_en_es

        with mock.patch("parse_sitemap.retrieve_sitemap", side_effect=fake_retrieve):
            urls = ps.retrieve_relevant_urls(
                "https://glosbe.com/sitemap.xml", "en", "es", max_urls=1
            )

        assert len(urls) == 1

    def test_deduplicates_across_chunks(self, sample_sitemap_index):
        """Duplicate URLs across chunks are deduplicated."""
        dup_chunk = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://glosbe.com/en/es/hello</loc></url>
  <url><loc>https://glosbe.com/en/es/hello</loc></url>
</urlset>"""

        def fake_retrieve(url):
            if url.endswith("sitemap.xml"):
                return sample_sitemap_index
            return dup_chunk

        with mock.patch("parse_sitemap.retrieve_sitemap", side_effect=fake_retrieve):
            urls = ps.retrieve_relevant_urls(
                "https://glosbe.com/sitemap.xml", "en", "es", max_urls=10
            )

        assert urls == ["https://glosbe.com/en/es/hello"]

    def test_skips_malformed_chunk(self, sample_sitemap_index,
                                   sample_sitemap_chunk_en_es,
                                   malformed_chunk_xml):
        """A malformed chunk is skipped without crashing."""
        call_count = {"n": 0}

        def fake_retrieve(url):
            call_count["n"] += 1
            if url.endswith("sitemap.xml"):
                return sample_sitemap_index
            if call_count["n"] == 2:
                return malformed_chunk_xml
            return sample_sitemap_chunk_en_es

        with mock.patch("parse_sitemap.retrieve_sitemap", side_effect=fake_retrieve):
            urls = ps.retrieve_relevant_urls(
                "https://glosbe.com/sitemap.xml", "en", "es", max_urls=10
            )

        # Should still get URLs from the good chunk
        assert "https://glosbe.com/en/es/hello" in urls

    def test_returns_empty_for_max_urls_zero(self, sample_sitemap_index):
        """max_urls=0 returns an empty list."""
        with mock.patch("parse_sitemap.retrieve_sitemap",
                        return_value=sample_sitemap_index):
            urls = ps.retrieve_relevant_urls(
                "https://glosbe.com/sitemap.xml", "en", "es", max_urls=0
            )
        assert urls == []

    def test_chunk_search_range(self, sample_sitemap_index):
        """chunk_search_range filters which chunks are scanned."""
        chunk_0 = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://glosbe.com/en/es/hello</loc></url>
</urlset>"""
        chunk_1 = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://glosbe.com/en/es/world</loc></url>
</urlset>"""
        chunk_2 = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://glosbe.com/en/es/foo</loc></url>
</urlset>"""

        def fake_retrieve(url):
            if url.endswith("sitemap.xml"):
                return sample_sitemap_index
            if "body_0000" in url:
                return chunk_0
            if "body_0001" in url:
                return chunk_1
            if "body_0002" in url:
                return chunk_2
            raise ps.SitemapError("unknown url: " + url)

        with mock.patch("parse_sitemap.retrieve_sitemap", side_effect=fake_retrieve):
            # Only search chunks 0 and 1
            urls = ps.retrieve_relevant_urls(
                "https://glosbe.com/sitemap.xml",
                "en", "es", max_urls=10,
                chunk_search_range=(0, 2),
            )

        assert "https://glosbe.com/en/es/hello" in urls
        assert "https://glosbe.com/en/es/world" in urls
        assert "https://glosbe.com/en/es/foo" not in urls

    def test_no_match_returns_empty(self, sample_sitemap_index):
        """No matching URLs returns an empty list."""
        no_match_chunk = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://glosbe.com/de/jp/hallo</loc></url>
</urlset>"""

        def fake_retrieve(url):
            if url.endswith("sitemap.xml"):
                return sample_sitemap_index
            return no_match_chunk

        with mock.patch("parse_sitemap.retrieve_sitemap", side_effect=fake_retrieve):
            urls = ps.retrieve_relevant_urls(
                "https://glosbe.com/sitemap.xml", "en", "es", max_urls=10
            )
        assert urls == []


class TestRetrieveSitemapRetry:
    """Tests for retry logic with exponential backoff."""

    def test_retries_on_429_then_succeeds(self):
        """429 responses are retried and eventually succeed."""
        call_count = {"n": 0}

        with mock.patch("parse_sitemap.requests.get") as mock_get, \
             mock.patch("parse_sitemap.time.sleep") as mock_sleep:

            def fake_get(url, **kwargs):
                call_count["n"] += 1
                r = mock.Mock()
                if call_count["n"] <= 2:
                    r.status_code = 429
                    r.content = b""
                    r.headers = {}
                else:
                    r.status_code = 200
                    r.content = b'<?xml version="1.0"?><sitemapindex></sitemapindex>'
                    r.headers = {}
                    r.raise_for_status = mock.Mock()
                return r

            mock_get.side_effect = fake_get

            result = ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

            assert "<sitemapindex>" in result
            assert call_count["n"] == 3
            # 2 backoff sleeps + 2 rate limiter sleeps (same host, 1s min interval)
            assert mock_sleep.call_count == 4

    def test_gives_up_after_max_retries_on_connection_error(self):
        """After MAX_RETRIES retries on connection error, raises SitemapError."""
        import requests

        with mock.patch("parse_sitemap.requests.get") as mock_get, \
             mock.patch("parse_sitemap.time.sleep"):

            mock_get.side_effect = requests.RequestException("connection error")

            with pytest.raises(ps.SitemapError):
                ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

            assert mock_get.call_count == ps.MAX_RETRIES + 1

    def test_gives_up_after_max_retries(self):
        """After MAX_RETRIES retries on 429, raises SitemapError."""
        with mock.patch("parse_sitemap.requests.get") as mock_get, \
             mock.patch("parse_sitemap.time.sleep"):

            mock_response = mock.Mock()
            mock_response.status_code = 429
            mock_response.content = b""
            mock_response.headers = {}
            mock_get.return_value = mock_response

            with pytest.raises(ps.SitemapError):
                ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

            assert mock_get.call_count == ps.MAX_RETRIES + 1

    def test_no_retry_on_404(self):
        """404 is not retried — raises immediately."""
        with mock.patch("parse_sitemap.requests.get") as mock_get, \
             mock.patch("parse_sitemap.time.sleep"):

            mock_response = mock.Mock()
            mock_response.status_code = 404
            mock_response.content = b""
            mock_response.headers = {}
            mock_response.raise_for_status = mock.Mock(
                side_effect=ps.SitemapError("404")
            )
            mock_get.return_value = mock_response

            with pytest.raises(ps.SitemapError):
                ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

            assert mock_get.call_count == 1


class TestRobotsTxt:
    """Tests for check_robots_txt."""

    def test_robots_txt_allows_scraping(self):
        """When robots.txt allows, check_robots_txt returns True."""
        with mock.patch("parse_sitemap.requests.get") as mock_get:
            mock_response = mock.Mock()
            mock_response.status_code = 200
            mock_response.text = """User-agent: *
Disallow: /private/
Allow: /"""
            mock_get.return_value = mock_response

            result = ps.check_robots_txt()
            assert result is True

    def test_robots_txt_non_200_returns_true(self):
        """Non-200 response logs warning and returns True (proceed anyway)."""
        with mock.patch("parse_sitemap.requests.get") as mock_get:
            mock_response = mock.Mock()
            mock_response.status_code = 404
            mock_get.return_value = mock_response

            result = ps.check_robots_txt()
            assert result is True

    def test_robots_txt_fetch_error_returns_true(self):
        """Fetch error logs warning and returns True (proceed anyway)."""
        with mock.patch("parse_sitemap.requests.get",
                        side_effect=Exception("network error")):
            result = ps.check_robots_txt()
            assert result is True

