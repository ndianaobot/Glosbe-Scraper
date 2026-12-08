"""Unit tests for collect_data.py — no network or browser required."""

from unittest import mock

import pytest

import collect_data as cd


class TestGlosbeCollectorParseHtml:
    """Tests for the static _parse_html method."""

    def test_empty_html_returns_empty_result(self):
        """Empty HTML returns empty meaning and no examples."""
        result = cd.GlosbeCollector._parse_html("", target_lang="es")
        assert result == {"es_meaning": "", "examples": []}

    def test_none_html_returns_empty_result(self):
        """None HTML returns empty meaning and no examples."""
        result = cd.GlosbeCollector._parse_html(None, target_lang="es")
        assert result == {"es_meaning": "", "examples": []}

    def test_dynamic_meaning_key(self):
        """The meaning key uses the target language code."""
        result = cd.GlosbeCollector._parse_html("", target_lang="my")
        assert "my_meaning" in result
        assert "english_meaning" not in result

    def test_extracts_meaning_and_examples(self, sample_word_page_html):
        """Realistic HTML yields meaning and split from/to examples."""
        result = cd.GlosbeCollector._parse_html(sample_word_page_html, target_lang="es")

        assert result["es_meaning"] == "greeting [..]"
        assert len(result["examples"]) == 2
        assert result["examples"][0] == {
            "from": "I said hello to Debby but she totally ignored me.",
            "to": "Le dije hola a Debby, pero me ignoró totalmente.",
        }
        assert result["examples"][1] == {
            "from": "But Green Arrow wanted me to say hello .",
            "to": "Pero Flecha Verde me pidió para darte un ¡ Aló !",
        }

    def test_no_translation_returns_empty(self, empty_word_page_html):
        """A page with no translation returns empty meaning/examples."""
        result = cd.GlosbeCollector._parse_html(empty_word_page_html, target_lang="es")
        assert result["es_meaning"] == ""
        assert result["examples"] == []

    def test_script_and_style_are_stripped(self):
        """Script and style tags don't interfere with parsing."""
        html = """<html><body>
        <script>var x = 1;</script>
        <style>body { color: red; }</style>
        <div class="translation__definition"><span>hola</span></div>
        </body></html>"""
        result = cd.GlosbeCollector._parse_html(html, target_lang="es")
        assert result["es_meaning"] == "hola"


class TestGlosbeCollectorFetchWordPage:
    """Tests for fetch_word_page with mocked selenium."""

    def test_fetch_word_page_returns_expected_shape(self):
        """fetch_word_page returns the correct dict shape."""
        collector = cd.GlosbeCollector(headless=True)

        mock_driver = mock.Mock()
        mock_driver.page_source = "<html></html>"

        with mock.patch.object(collector, "_get_driver", return_value=mock_driver):
            with mock.patch("collect_data.sleep"):
                result = collector.fetch_word_page("en", "es", "hello", sleep_time=0.01)

        assert "es_meaning" in result
        assert "examples" in result
        assert result["es_meaning"] == ""
        assert result["examples"] == []

    def test_collect_words_iterates_all_words(self):
        """collect_words calls fetch_word_page for each word."""
        collector = cd.GlosbeCollector(headless=True)

        with mock.patch.object(collector, "fetch_word_page") as mock_fetch:
            mock_fetch.side_effect = [
                {"es_meaning": "hola", "examples": []},
                {"es_meaning": "mundo", "examples": []},
            ]
            with mock.patch("collect_data.sleep"):
                result = collector.collect_words(["hello", "world"], "en", "es", sleep_time=0.01)

        assert mock_fetch.call_count == 2
        assert list(result.keys()) == ["hello", "world"]
        assert result["hello"]["es_meaning"] == "hola"
        assert result["world"]["es_meaning"] == "mundo"

    def test_close_quits_driver(self):
        """close() quits the WebDriver."""
        collector = cd.GlosbeCollector(headless=True)
        mock_driver = mock.Mock()
        collector._driver = mock_driver

        collector.close()

        mock_driver.quit.assert_called_once()
        assert collector._driver is None

    def test_close_with_no_driver_is_noop(self):
        """close() with no driver doesn't crash."""
        collector = cd.GlosbeCollector(headless=True)
        # Should not raise
        collector.close()


class TestGlosbeCollectorMakeDriver:
    """Tests for driver creation (no actual browser launched)."""

    def test_make_driver_firefox_headless(self):
        """Firefox headless creates options with -headless argument."""
        collector = cd.GlosbeCollector(browser="firefox", headless=True)

        with mock.patch("collect_data.webdriver.Firefox") as mock_firefox:
            with mock.patch("collect_data.FirefoxOptions") as mock_opts:
                mock_options_instance = mock.Mock()
                mock_opts.return_value = mock_options_instance
                collector._make_driver("firefox", True)

                mock_options_instance.add_argument.assert_called_with("-headless")
                mock_firefox.assert_called_once_with(options=mock_options_instance)

    def test_make_driver_chrome_headless(self):
        """Chrome headless creates options with --headless=new argument."""
        collector = cd.GlosbeCollector(browser="chrome", headless=True)

        with mock.patch("collect_data.webdriver.Chrome") as mock_chrome:
            with mock.patch("collect_data.ChromeOptions") as mock_opts:
                mock_options_instance = mock.Mock()
                mock_opts.return_value = mock_options_instance
                collector._make_driver("chrome", True)

                mock_options_instance.add_argument.assert_any_call("--headless=new")
                mock_chrome.assert_called_once_with(options=mock_options_instance)
