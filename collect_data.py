"""Glosbe word-page data collection.

Provides a class of static methods that visit a Glosbe word page
(glosbe.com/{from}/{to}/{word}) and scrape the English meaning and example
sentences using selenium + beautifulsoup4. Results are stored in a dict keyed
by word:

    {word: {"english_meaning": str, "examples": [str, ...]}}

A configurable sleep time is applied between requests to be respectful of
glosbe's servers.
"""

from time import sleep

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.firefox.options import Options as FirefoxOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import WebDriverException, TimeoutException


class GlosbeCollector:
    """Static-methods collector for Glosbe word meanings and examples."""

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

    def __init__(self, browser="chrome", headless=True, page_load_timeout=30):
        """Store browser preferences; the WebDriver is created per request.

        Args:
            browser (str): "chrome" or "firefox".
            headless (bool): run the browser headless.
            page_load_timeout (seconds): page load timeout.
        """
        self.browser = browser
        self.headless = headless
        self.page_load_timeout = page_load_timeout

    # ------------------------------------------------------------------ #
    # Public static API
    # ------------------------------------------------------------------ #
    @staticmethod
    def fetch_word_page(from_lang, to_lang, word, sleep_time=1.0,
                        browser="chrome", headless=True):
        """Scrape a single Glosbe word page.

        Args:
            from_lang (str): source language code (e.g. "en").
            to_lang (str): target language code (e.g. "es").
            word (str): the word to look up.
            sleep_time (float): seconds to sleep after the request.
            browser (str): "chrome" or "firefox".
            headless (bool): run headless.

        Returns:
            dict: {"english_meaning": str, "examples": [str, ...]}.
                  Missing data is represented by "" and [].
        """
        url = f"https://glosbe.com/{from_lang}/{to_lang}/{word}"
        driver = None
        try:
            driver = GlosbeCollector._make_driver(
                browser=browser, headless=headless
            )
            driver.set_page_load_timeout(30)
            driver.get(url)

            # Wait for the page to render meaning/example content.
            try:
                WebDriverWait(driver, 10).until(
                    EC.presence_of_element_located(
                        (By.CSS_SELECTOR, ".text, .meaning, .example, div.translation")
                    )
                )
            except TimeoutException:
                # Page may legitimately have no translation; continue and
                # return empty results rather than crashing.
                pass

            html = driver.page_source
        except WebDriverException as exc:
            print(f"Warning: selenium failed for {url!r}: {exc}")
            html = ""
        finally:
            if driver is not None:
                try:
                    driver.quit()
                except WebDriverException:
                    pass

        result = GlosbeCollector._parse_html(html)
        sleep(sleep_time)
        return result

    @staticmethod
    def collect_words(words, from_lang, to_lang, sleep_time=1.0,
                      browser="chrome", headless=True):
        """Collect meanings and examples for a list of words.

        Args:
            words (list[str]): words to look up.
            from_lang (str): source language code.
            to_lang (str): target language code.
            sleep_time (float): seconds to sleep between requests.
            browser (str): "chrome" or "firefox".
            headless (bool): run headless.

        Returns:
            dict: {word: {"english_meaning": str, "examples": [str, ...]}}.
        """
        data = {}
        for word in words:
            data[word] = GlosbeCollector.fetch_word_page(
                from_lang=from_lang,
                to_lang=to_lang,
                word=word,
                sleep_time=sleep_time,
                browser=browser,
                headless=headless,
            )
        return data

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    @staticmethod
    def _make_driver(browser, headless):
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

    @staticmethod
    def _parse_html(html):
        """Parse HTML into {"english_meaning": str, "examples": [{"from": str, "to": str}, ...]}."""
        if not html:
            return {"english_meaning": "", "examples": []}

        soup = BeautifulSoup(html, "lxml")

        # Remove script/style noise.
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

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

        return {"english_meaning": meaning, "examples": examples}
