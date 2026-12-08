"""Unit tests for Cloudflare challenge/block detection and fail-loud handling."""

from unittest import mock

import pytest
from selenium.common.exceptions import TimeoutException

import cli
import collect_data as cd
import glosbe_scraper as gs
import parse_sitemap as ps
from cloudflare import (
    CloudflareBlockedError,
    detect_cloudflare_block,
    raise_if_cloudflare_blocked,
)

CLOUDFLARE_CHALLENGE_HTML = """<!DOCTYPE html><html lang="en-US">
<head><title>Just a moment...</title></head>
<body>
<script>
window._cf_chl_opt = {cType: 'managed'};
var a = document.createElement('script');
a.src = '/cdn-cgi/challenge-platform/h/g/orchestrate/chl_page/v1?ray=abc';
</script>
</body></html>"""

CLOUDFLARE_BLOCK_HTML = """<!DOCTYPE html><html>
<head><title>Attention Required! | Cloudflare</title></head>
<body><div id="cf-error-details">Sorry, you have been blocked</div></body>
</html>"""


class TestDetectCloudflareBlock:
    """Tests for cloudflare.detect_cloudflare_block and raise_if_cloudflare_blocked."""

    def test_detects_managed_challenge_html(self):
        reason = detect_cloudflare_block(html=CLOUDFLARE_CHALLENGE_HTML)
        assert reason is not None

    def test_detects_attention_required_html(self):
        reason = detect_cloudflare_block(html=CLOUDFLARE_BLOCK_HTML)
        assert reason is not None

    def test_detects_cf_mitigated_header_case_insensitive(self):
        reason = detect_cloudflare_block(headers={"CF-Mitigated": "challenge"})
        assert reason is not None

    def test_detects_403_with_cloudflare_server_header(self):
        reason = detect_cloudflare_block(
            status_code=403,
            headers={"Server": "cloudflare"},
        )
        assert reason is not None

    def test_detects_403_with_cf_ray_header(self):
        reason = detect_cloudflare_block(
            status_code=403,
            headers={"CF-Ray": "a6693bd518b7f282-ORD"},
        )
        assert reason is not None

    def test_ignores_dictionary_words_on_real_glosbe_page(self):
        """Words like 'moment', 'challenge', 'blocked', 'cloudflare' must not trigger."""
        html = """<!DOCTYPE html><html><head><title>challenge in Spanish</title></head>
        <body>
          <div class="translation__definition"><span>a difficult moment or challenge</span></div>
          <h1 class="translation__item__pharse" lang="es">desafío</h1>
          <div class="translation__example">
            <p>Cloudflare blocked the request in a moment.</p>
            <p>Cloudflare bloqueó la solicitud en un momento.</p>
          </div>
        </body></html>"""
        assert detect_cloudflare_block(html=html, status_code=200, headers={"Server": "cloudflare"}) is None

    def test_ignores_non_cloudflare_403(self):
        assert detect_cloudflare_block(status_code=403, headers={"Server": "nginx"}) is None

    def test_raise_if_cloudflare_blocked_raises_with_context(self):
        with pytest.raises(CloudflareBlockedError) as exc_info:
            raise_if_cloudflare_blocked(
                "https://glosbe.com/en/es/hello",
                html=CLOUDFLARE_CHALLENGE_HTML,
                status_code=403,
            )
        assert exc_info.value.url == "https://glosbe.com/en/es/hello"
        assert exc_info.value.status_code == 403
        assert "https://glosbe.com/en/es/hello" in str(exc_info.value)


class TestSitemapCloudflareHandling:
    """Tests for Cloudflare detection in parse_sitemap.py."""

    def test_retrieve_sitemap_fails_fast_on_403_cloudflare_block(self):
        with mock.patch("parse_sitemap.requests.get") as mock_get, \
             mock.patch("parse_sitemap.time.sleep"):
            mock_response = mock.Mock()
            mock_response.status_code = 403
            mock_response.headers = {"Server": "cloudflare", "CF-Ray": "12345"}
            mock_response.content = CLOUDFLARE_BLOCK_HTML.encode("utf-8")
            mock_get.return_value = mock_response

            with pytest.raises(CloudflareBlockedError):
                ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

            assert mock_get.call_count == 1

    def test_retrieve_sitemap_fails_fast_on_503_cloudflare_challenge(self):
        """503 with Cloudflare challenge HTML must not retry 3 times."""
        with mock.patch("parse_sitemap.requests.get") as mock_get, \
             mock.patch("parse_sitemap.time.sleep"):
            mock_response = mock.Mock()
            mock_response.status_code = 503
            mock_response.headers = {"Server": "cloudflare"}
            mock_response.content = CLOUDFLARE_CHALLENGE_HTML.encode("utf-8")
            mock_get.return_value = mock_response

            with pytest.raises(CloudflareBlockedError):
                ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

            assert mock_get.call_count == 1

    def test_retrieve_sitemap_raises_on_200_cloudflare_challenge_html(self):
        with mock.patch("parse_sitemap.requests.get") as mock_get:
            mock_response = mock.Mock()
            mock_response.status_code = 200
            mock_response.headers = {"Server": "cloudflare"}
            mock_response.content = CLOUDFLARE_CHALLENGE_HTML.encode("utf-8")
            mock_response.raise_for_status = mock.Mock()
            mock_get.return_value = mock_response

            with pytest.raises(CloudflareBlockedError):
                ps.retrieve_sitemap("https://glosbe.com/sitemap.xml")

    def test_retrieve_relevant_urls_propagates_cloudflare_error_on_index(self):
        with mock.patch(
            "parse_sitemap.retrieve_sitemap",
            side_effect=CloudflareBlockedError("blocked", url="https://glosbe.com/sitemap.xml"),
        ):
            with pytest.raises(CloudflareBlockedError):
                ps.retrieve_relevant_urls("https://glosbe.com/sitemap.xml", "en", "es", max_urls=5)

    def test_retrieve_relevant_urls_propagates_cloudflare_error_on_chunk(self, sample_sitemap_index):
        def fake_retrieve(url):
            if url.endswith("sitemap.xml"):
                return sample_sitemap_index
            raise CloudflareBlockedError("blocked", url=url)

        with mock.patch("parse_sitemap.retrieve_sitemap", side_effect=fake_retrieve):
            with pytest.raises(CloudflareBlockedError):
                ps.retrieve_relevant_urls("https://glosbe.com/sitemap.xml", "en", "es", max_urls=5)


class TestCollectorCloudflareHandling:
    """Tests for Cloudflare detection in collect_data.py."""

    def test_fetch_word_page_allows_transient_challenge_to_resolve(self):
        """If WebDriverWait succeeds after a transient challenge, scraping succeeds."""
        collector = cd.GlosbeCollector(headless=True, wait_timeout=15.0)
        mock_driver = mock.Mock()
        mock_driver.page_source = (
            '<html><body><div class="translation__definition">'
            "<span>greeting</span></div></body></html>"
        )

        with mock.patch.object(collector, "_get_driver", return_value=mock_driver), \
             mock.patch("collect_data.WebDriverWait") as mock_wait, \
             mock.patch("collect_data.sleep"):
            result = collector.fetch_word_page("en", "es", "hello", sleep_time=0.01)

        mock_wait.assert_called_once_with(mock_driver, 15.0)
        assert result["es_meaning"] == "greeting"

    def test_fetch_word_page_uses_per_call_wait_timeout_override(self):
        collector = cd.GlosbeCollector(headless=True, wait_timeout=10.0)
        mock_driver = mock.Mock()
        mock_driver.page_source = "<html></html>"

        with mock.patch.object(collector, "_get_driver", return_value=mock_driver), \
             mock.patch("collect_data.WebDriverWait") as mock_wait, \
             mock.patch("collect_data.sleep"):
            collector.fetch_word_page("en", "es", "hello", sleep_time=0.01, wait_timeout=25.0)

        mock_wait.assert_called_once_with(mock_driver, 25.0)

    def test_fetch_word_page_detects_challenge_after_wait_timeout(self):
        collector = cd.GlosbeCollector(headless=True, wait_timeout=12.0)
        mock_driver = mock.Mock()
        mock_driver.page_source = CLOUDFLARE_CHALLENGE_HTML

        with mock.patch.object(collector, "_get_driver", return_value=mock_driver), \
             mock.patch("collect_data.WebDriverWait") as mock_wait, \
             mock.patch("collect_data.sleep") as mock_sleep:
            mock_wait.return_value.until.side_effect = TimeoutException("timed out")
            with pytest.raises(CloudflareBlockedError):
                collector.fetch_word_page("en", "es", "hello", sleep_time=1.0)

        mock_wait.assert_called_once_with(mock_driver, 12.0)
        mock_sleep.assert_not_called()

    def test_collect_words_stops_on_first_cloudflare_block(self):
        collector = cd.GlosbeCollector(headless=True)
        with mock.patch.object(
            collector,
            "fetch_word_page",
            side_effect=CloudflareBlockedError("blocked", url="https://glosbe.com/en/es/hello"),
        ) as mock_fetch:
            with pytest.raises(CloudflareBlockedError):
                collector.collect_words(["hello", "world"], "en", "es")

        assert mock_fetch.call_count == 1


class TestScraperAndCliCloudflareHandling:
    """Tests for cleanup and error reporting in glosbe_scraper.py and cli.py."""

    def test_scrape_urls_closes_collector_on_cloudflare_error(self):
        scraper = gs.GlosbeScraper("en", "es")
        scraper.urls = ["https://glosbe.com/en/es/hello"]

        with mock.patch.object(
            scraper._collector,
            "collect_words",
            side_effect=CloudflareBlockedError("blocked"),
        ), mock.patch.object(scraper._collector, "close") as mock_close:
            with pytest.raises(CloudflareBlockedError):
                scraper.scrape_urls()

        mock_close.assert_called_once()

    def test_cli_returns_nonzero_and_skips_output_on_cloudflare_error(self, tmp_path, capsys):
        out_file = tmp_path / "out.json"
        with mock.patch("cli.GlosbeScraper") as mock_scraper_cls:
            instance = mock_scraper_cls.return_value
            instance.run.side_effect = CloudflareBlockedError(
                "Cloudflare blocked/challenged request to 'https://glosbe.com/sitemap.xml'"
            )
            exit_code = cli.main(["--from", "en", "--to", "es", "--output", str(out_file)])

        assert exit_code == 1
        instance.close.assert_called_once()
        assert not out_file.exists()
        captured = capsys.readouterr()
        assert "Cloudflare" in captured.err
        assert captured.out == ""

    def test_cli_passes_wait_timeout_to_scraper(self, capsys):
        with mock.patch("cli.GlosbeScraper") as mock_scraper_cls:
            instance = mock_scraper_cls.return_value
            instance.run.return_value = {}
            exit_code = cli.main(["--from", "en", "--to", "es", "--wait-timeout", "25"])

        assert exit_code == 0
        assert mock_scraper_cls.call_args.kwargs["wait_timeout"] == 25.0
        capsys.readouterr()

    def test_cli_rejects_nonpositive_wait_timeout(self):
        with pytest.raises(SystemExit) as exc_info:
            cli.main(["--from", "en", "--to", "es", "--wait-timeout", "0"])
        assert exc_info.value.code == 2

    def test_default_wait_timeout_is_80(self):
        assert cd.GlosbeCollector().wait_timeout == 80.0
        assert gs.GlosbeScraper("en", "es").wait_timeout == 80.0
        args = cli.build_parser().parse_args(["--from", "en", "--to", "es"])
        assert args.wait_timeout == 80.0
