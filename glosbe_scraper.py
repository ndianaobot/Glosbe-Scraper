"""Glosbe scraper — coherent library class.

Ties together sitemap URL discovery (parse_sitemap) and per-word data
collection (collect_data) into a single callable class:

    scraper = GlosbeScraper(from_lang="en", to_lang="es", max_urls=10)
    data = scraper.run()   # {word: {"es_meaning": ..., "examples": [...]}}
"""

from parse_sitemap import retrieve_relevant_urls
from collect_data import GlosbeCollector


class GlosbeScraper:
    """Coherent scraper that discovers language-pair URLs and collects data.

    Args:
        from_lang (str): source language code (e.g. "en").
        to_lang (str): target language code (e.g. "es").
        max_urls (int | None): maximum number of word URLs to discover.
            None means no cap.
        sleep_time (float): seconds to sleep between word requests.
        browser (str): "chrome" or "firefox" for selenium.
        headless (bool): run the browser headless.
        max_workers (int): concurrent sitemap chunk downloads during
            discovery. Defaults to 8.
        chunk_search_range (tuple[int, int] | None): optional
            (start, end) chunk index range to search during discovery.
        wait_timeout (float): seconds to wait for page content (and allow
            transient Cloudflare checks to resolve) before timing out.
            Defaults to 10.0.
    """

    def __init__(self, from_lang, to_lang, max_urls=None, sleep_time=1.0,
                 browser="firefox", headless=True,
                 max_workers=8, chunk_search_range=None, wait_timeout=10.0):
        self.from_lang = from_lang
        self.to_lang = to_lang
        self.max_urls = max_urls
        self.sleep_time = sleep_time
        self.browser = browser
        self.headless = headless
        self.max_workers = max_workers
        self.chunk_search_range = chunk_search_range
        self.wait_timeout = wait_timeout

        self.urls = []
        self.data = {}
        self._collector = GlosbeCollector(
            browser=browser, headless=headless, wait_timeout=wait_timeout
        )

    def close(self):
        """Close the underlying browser."""
        self._collector.close()

    def discover_urls(self):
        """Discover word URLs for the configured language pair.

        Calls retrieve_relevant_urls from parse_sitemap.py and stores the
        result in self.urls.

        Returns:
            list[str]: the discovered URLs.
        """
        effective_max = self.max_urls if self.max_urls is not None else 0
        # retrieve_relevant_urls treats max_urls <= 0 as "return none", so
        # pass a large cap when the user wants no limit.
        max_urls = effective_max if effective_max > 0 else 1000000
        self.urls = retrieve_relevant_urls(
            url="https://glosbe.com/sitemap.xml",
            from_lang=self.from_lang,
            to_lang=self.to_lang,
            max_urls=max_urls,
            max_workers=self.max_workers,
            chunk_search_range=self.chunk_search_range,
        )
        return self.urls

    @staticmethod
    def _word_from_url(url):
        """Extract the word from a Glosbe word-page URL.

        e.g. "https://glosbe.com/en/es/hello" -> "hello"
        """
        return url.rstrip("/").split("/")[-1]

    def scrape_urls(self, urls=None):
        """Scrape meaning + examples for the given (or discovered) URLs.

        Args:
            urls (list[str] | None): URLs to scrape. Defaults to self.urls.

        Returns:
            dict: {word: {"es_meaning": ..., "examples": [...]}}.
        """
        target = self.urls if urls is None else urls
        words = [self._word_from_url(u) for u in target]

        try:
            collected = self._collector.collect_words(
                words=words,
                from_lang=self.from_lang,
                to_lang=self.to_lang,
                sleep_time=self.sleep_time,
            )
        finally:
            self._collector.close()

        self.data = collected
        return self.data

    def run(self):
        """Run the full pipeline: discover URLs, then scrape data.

        Returns:
            dict: {word: {"es_meaning": ..., "examples": [...]}}.
        """
        self.discover_urls()
        self.data = self.scrape_urls()
        return self.data

    def __repr__(self):
        return (
            f"GlosbeScraper(from_lang={self.from_lang!r}, "
            f"to_lang={self.to_lang!r}, max_urls={self.max_urls!r}, "
            f"urls_discovered={len(self.urls)}, words_scraped={len(self.data)})"
        )


if __name__ == "__main__":
    # Minimal CLI smoke hook (full CLI is Step 6).
    import sys

    from_lang = sys.argv[1] if len(sys.argv) > 1 else "en"
    to_lang = sys.argv[2] if len(sys.argv) > 2 else "es"
    max_urls = int(sys.argv[3]) if len(sys.argv) > 3 else 3

    scraper = GlosbeScraper(from_lang=from_lang, to_lang=to_lang,
                            max_urls=max_urls)
    data = scraper.run()
    print(scraper)
    for word, info in list(data.items())[:5]:
        meaning_key = f"{to_lang}_meaning"
        print(f"  {word!r}: meaning={info.get(meaning_key, '')!r} "
              f"examples={info['examples']}")
