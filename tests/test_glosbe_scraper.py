"""Unit tests for glosbe_scraper.py — no network or browser required."""

from unittest import mock

import pytest

import glosbe_scraper as gs


class TestGlosbeScraperInit:
    """Tests for GlosbeScraper initialization."""

    def test_default_values(self):
        """Default constructor values are correct."""
        scraper = gs.GlosbeScraper("en", "es")
        assert scraper.from_lang == "en"
        assert scraper.to_lang == "es"
        assert scraper.max_urls is None
        assert scraper.sleep_time == 1.0
        assert scraper.browser == "firefox"
        assert scraper.headless is True
        assert scraper.max_workers == 8
        assert scraper.chunk_search_range is None
        assert scraper.urls == []
        assert scraper.data == {}

    def test_custom_values(self):
        """Custom constructor values are stored correctly."""
        scraper = gs.GlosbeScraper(
            "en", "my", max_urls=10, sleep_time=3.0,
            browser="chrome", headless=False, max_workers=4,
            chunk_search_range=(2100, 2200),
        )
        assert scraper.from_lang == "en"
        assert scraper.to_lang == "my"
        assert scraper.max_urls == 10
        assert scraper.sleep_time == 3.0
        assert scraper.browser == "chrome"
        assert scraper.headless is False
        assert scraper.max_workers == 4
        assert scraper.chunk_search_range == (2100, 2200)

    def test_creates_collector(self):
        """A GlosbeCollector instance is created on init."""
        scraper = gs.GlosbeScraper("en", "es")
        assert scraper._collector is not None
        assert scraper._collector.browser == "firefox"
        assert scraper._collector.headless is True


class TestGlosbeScraperDiscoverUrls:
    """Tests for discover_urls with mocked retrieve_relevant_urls."""

    def test_discovers_urls(self):
        """discover_urls calls retrieve_relevant_urls and stores results."""
        scraper = gs.GlosbeScraper("en", "es", max_urls=3)

        mock_urls = [
            "https://glosbe.com/en/es/hello",
            "https://glosbe.com/en/es/world",
            "https://glosbe.com/en/es/foo",
        ]
        with mock.patch("glosbe_scraper.retrieve_relevant_urls",
                        return_value=mock_urls) as mock_retrieve:
            result = scraper.discover_urls()

        assert result == mock_urls
        assert scraper.urls == mock_urls
        mock_retrieve.assert_called_once_with(
            url="https://glosbe.com/sitemap.xml",
            from_lang="en",
            to_lang="es",
            max_urls=3,
            max_workers=8,
            chunk_search_range=None,
        )

    def test_max_urls_none_uses_large_cap(self):
        """max_urls=None passes a large cap to retrieve_relevant_urls."""
        scraper = gs.GlosbeScraper("en", "es", max_urls=None)
        with mock.patch("glosbe_scraper.retrieve_relevant_urls",
                        return_value=[]) as mock_retrieve:
            scraper.discover_urls()
        assert mock_retrieve.call_args.kwargs["max_urls"] == 1000000


class TestGlosbeScraperScrapeUrls:
    """Tests for scrape_urls with mocked collector."""

    def test_scrape_urls_extracts_words(self):
        """scrape_urls extracts words from URLs and collects data."""
        scraper = gs.GlosbeScraper("en", "es")
        scraper.urls = [
            "https://glosbe.com/en/es/hello",
            "https://glosbe.com/en/es/world",
        ]

        mock_data = {
            "hello": {"es_meaning": "hola", "examples": []},
            "world": {"es_meaning": "mundo", "examples": []},
        }
        with mock.patch.object(scraper._collector, "collect_words",
                               return_value=mock_data) as mock_collect:
            result = scraper.scrape_urls()

        assert result == mock_data
        assert scraper.data == mock_data
        mock_collect.assert_called_once_with(
            words=["hello", "world"],
            from_lang="en",
            to_lang="es",
            sleep_time=1.0,
        )

    def test_scrape_urls_uses_custom_urls(self):
        """scrape_urls accepts a custom urls list."""
        scraper = gs.GlosbeScraper("en", "es")
        custom_urls = ["https://glosbe.com/en/es/test"]

        mock_data = {"test": {"es_meaning": "prueba", "examples": []}}
        with mock.patch.object(scraper._collector, "collect_words",
                               return_value=mock_data):
            scraper.scrape_urls(urls=custom_urls)

        assert scraper.data == mock_data


class TestGlosbeScraperRun:
    """Tests for run() — end-to-end orchestration with mocks."""

    def test_run_calls_discover_and_scrape(self):
        """run() calls discover_urls then scrape_urls and returns data."""
        scraper = gs.GlosbeScraper("en", "es", max_urls=3)

        mock_urls = ["https://glosbe.com/en/es/hello"]
        mock_data = {"hello": {"es_meaning": "hola", "examples": []}}

        with mock.patch.object(scraper, "discover_urls",
                               return_value=mock_urls) as mock_discover:
            with mock.patch.object(scraper, "scrape_urls",
                                   return_value=mock_data) as mock_scrape:
                result = scraper.run()

        mock_discover.assert_called_once()
        mock_scrape.assert_called_once()
        assert result == mock_data

    def test_run_returns_data(self):
        """run() returns the collected data dict."""
        scraper = gs.GlosbeScraper("en", "es", max_urls=1)
        mock_data = {"hello": {"es_meaning": "hola", "examples": []}}
        with mock.patch.object(scraper, "discover_urls", return_value=[]):
            with mock.patch.object(scraper, "scrape_urls",
                                   return_value=mock_data):
                result = scraper.run()
        assert result == mock_data


class TestGlosbeScraperRepr:
    """Tests for __repr__."""

    def test_repr_contains_key_info(self):
        """__repr__ includes from_lang, to_lang, max_urls, and counts."""
        scraper = gs.GlosbeScraper("en", "es", max_urls=5)
        scraper.urls = ["u1", "u2"]
        scraper.data = {"w1": {}, "w2": {}}

        rep = repr(scraper)
        assert "en" in rep
        assert "es" in rep
        assert "5" in rep
        assert "urls_discovered=2" in rep
        assert "words_scraped=2" in rep


class TestGlosbeScraperClose:
    """Tests for close()."""

    def test_close_closes_collector(self):
        """close() calls the collector's close method."""
        scraper = gs.GlosbeScraper("en", "es")
        with mock.patch.object(scraper._collector, "close") as mock_close:
            scraper.close()
            mock_close.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__])
