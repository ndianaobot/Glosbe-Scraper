"""Glosbe word-page data collection.

Provides a collector class that visits Glosbe word pages
(glosbe.com/{from}/{to}/{word}) and scrapes the English meaning and example
sentences using selenium + beautifulsoup4. Results are stored in a dict keyed
by word:

    {word: {"es_meaning": str, "examples": [{"from": str, "to": str}]}}

A single browser instance is reused across all words (much faster than
launching/quitting Firefox per word, and less likely to trigger Cloudflare).

A configurable sleep time is applied between requests to be respectful of
glosbe's servers.
"""

import logging
from time import sleep

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.firefox.options import Options as FirefoxOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import WebDriverException, TimeoutException

from cloudflare import CloudflareBlockedError, raise_if_cloudflare_blocked

logger = logging.getLogger(__name__)


class GlosbeCollector:
    """Collector for Glosbe word meanings and examples.

    Reuses a single WebDriver instance across all words in a batch.
    """

    # Selectors verified against a real glosbe word page
    # (https://glosbe.com/en/es/hello) via selenium + Firefox headless.
    # Glosbe's markup may change; update these if scraping breaks.
    MEANING_SELECTORS = [
        ".translation__definition",   # definition text (e.g. "greeting")
        ".translation__item__pharse", # the translation word itself (e.g. "hola")
        ".phrase__translation__summary",  # part-of-speech + gloss summary
    ]
    EXAMPLE_SELECTORS = [
        ".translation__example",  # example sentence pairs (source + translation)
    ]

    def __init__(self, browser="firefox", headless=True, page_load_timeout=30,
                 wait_timeout=80.0):
        """Store browser preferences. The WebDriver is created lazily on first use.

        Args:
            browser (str): "chrome" or "firefox".
            headless (bool): run the browser headless.
            page_load_timeout (seconds): page load timeout.
            wait_timeout (float): seconds to wait for page content (and allow
                any transient Cloudflare JS check to resolve) before timing out.
        """
        self.browser = browser
        self.headless = headless
        self.page_load_timeout = page_load_timeout
        self.wait_timeout = wait_timeout
        self._driver = None

    # ------------------------------------------------------------------ #
    # Driver management
    # ------------------------------------------------------------------ #
    def _get_driver(self):
        """Lazily create and return a WebDriver instance (reused across calls)."""
        if self._driver is None:
            self._driver = self._make_driver(
                browser=self.browser, headless=self.headless
            )
            self._driver.set_page_load_timeout(self.page_load_timeout)
        return self._driver

    def _make_driver(self, browser, headless):
        """Create and return a configured WebDriver instance."""
        if browser.lower() == "firefox":
            options = FirefoxOptions()
            if headless:
                options.add_argument("-headless")
            return webdriver.Firefox(options=options)

        # Default: Chrome
        options = ChromeOptions()
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument(
            "--user-agent=glosbe-scraper/0.1.0 (temporary stopgap)"
        )
        return webdriver.Chrome(options=options)

    def close(self):
        """Quit the WebDriver if it's open."""
        if self._driver is not None:
            try:
                self._driver.quit()
            except WebDriverException:
                pass
            self._driver = None

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def fetch_word_page(self, from_lang, to_lang, word, sleep_time=1.0,
                        wait_timeout=None):
        """Scrape a single Glosbe word page using the shared browser.

        Args:
            from_lang (str): source language code (e.g. "en").
            to_lang (str): target language code (e.g. "es").
            word (str): the word to look up.
            sleep_time (float): seconds to sleep after the request.
            wait_timeout (float | None): seconds to wait for page content
                before timing out. Defaults to ``self.wait_timeout``.

        Returns:
            dict: {{to_lang}_meaning: str, "examples": [{"from": str, "to": str}]}.
                  Missing data is represented by "" and [].
        """
        effective_wait = self.wait_timeout if wait_timeout is None else wait_timeout
        url = f"https://glosbe.com/{from_lang}/{to_lang}/{word}"
        html = ""
        try:
            driver = self._get_driver()
            driver.get(url)

            # Wait for the page to render meaning/example content (and give
            # transient Cloudflare JS checks time to auto-resolve).
            try:
                WebDriverWait(driver, effective_wait).until(
                    EC.presence_of_element_located(
                        (By.CSS_SELECTOR,
                         ".translation__definition, .translation__item__pharse, "
                         ".translation__example, .phrase__translation__summary")
                    )
                )
            except TimeoutException:
                # Only fail on Cloudflare if the challenge/block is still
                # present after the wait timeout expires.
                raise_if_cloudflare_blocked(url, html=driver.page_source)
                # Page may legitimately have no translation; continue and
                # return empty results rather than crashing.
                logger.warning("Timeout waiting for content on %s", url)

            html = driver.page_source
        except CloudflareBlockedError:
            raise
        except WebDriverException as exc:
            logger.warning("Selenium failed for %s: %s", url, exc)
            html = ""

        result = self._parse_html(html, target_lang=to_lang)
        sleep(sleep_time)
        return result

    def collect_words(self, words, from_lang, to_lang, sleep_time=1.0):
        """Collect meanings and examples for a list of words.

        Uses a single browser instance reused across all words.

        Args:
            words (list[str]): words to look up.
            from_lang (str): source language code.
            to_lang (str): target language code.
            sleep_time (float): seconds to sleep between requests.

        Returns:
            dict: {word: {"es_meaning": str, "examples": [{"from": str, "to": str}]}}.
        """
        data = {}
        total = len(words)
        for i, word in enumerate(words, 1):
            logger.info("[%d/%d] Scraping %s -> %s: %s",
                        i, total, from_lang, to_lang, word)
            data[word] = self.fetch_word_page(
                from_lang=from_lang,
                to_lang=to_lang,
                word=word,
                sleep_time=sleep_time,
            )
        return data

    # ------------------------------------------------------------------ #
    # Parsing
    # ------------------------------------------------------------------ #
    @staticmethod
    def _parse_html(html, target_lang="english"):
        """Parse HTML into {target_lang}_meaning and examples.

        Args:
            html (str): Raw page HTML.
            target_lang (str): Target language code, used for the meaning key
                (e.g. "es" -> "es_meaning"). Defaults to "english".

        Returns:
            dict: {{target_lang}_meaning: str, "examples": [{"from": str, "to": str}, ...]}.
                  Missing data is represented by "" and [].
        """
        if not html:
            return {f"{target_lang}_meaning": "", "examples": []}

        soup = BeautifulSoup(html, "lxml")

        # Remove script/style noise.
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

        meaning_key = f"{target_lang}_meaning"
        meaning = ""
        for selector in GlosbeCollector.MEANING_SELECTORS:
            node = soup.select_one(selector)
            if node:
                meaning = node.get_text(" ", strip=True)
                if meaning:
                    break

        examples = []
        for selector in GlosbeCollector.EXAMPLE_SELECTORS:
            nodes = soup.select(selector)
            if nodes:
                for node in nodes:
                    # Each .translation__example contains two <p> elements:
                    # first = source language sentence, second = target language sentence.
                    ps = node.find_all("p", recursive=False)
                    if len(ps) >= 2:
                        from_text = ps[0].get_text(" ", strip=True)
                        to_text = ps[1].get_text(" ", strip=True)
                        if from_text or to_text:
                            examples.append({"from": from_text, "to": to_text})
                    elif len(ps) == 1:
                        # Fallback: single paragraph, treat as from only.
                        single = ps[0].get_text(" ", strip=True)
                        if single:
                            examples.append({"from": single, "to": ""})
                if examples:
                    break

        return {meaning_key: meaning, "examples": examples}
