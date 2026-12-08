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
