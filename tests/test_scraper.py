import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import pytest
from amazonwatch.scraper import parse_price, parse_html, extract_url, ASIN_RE, ScrapeError


@pytest.mark.parametrize("text,val", [
    ("1.234,56 €", 1234.56), ("$1,234.56", 1234.56), ("12,99€", 12.99),
    ("EUR 19.99", 19.99), ("1.234 €", 1234.0), ("49 €", 49.0), ("1.234.567,89", 1234567.89),
])
def test_parse_price(text, val):
    assert parse_price(text)[0] == val


def test_html():
    html = '<span id="productTitle"> Cosa  buena </span><div id="corePrice_feature_div"><span class="a-price"><span class="a-offscreen">24,95 €</span></span></div>'
    assert parse_html(html) == ("Cosa buena", 24.95, "€")


def test_captcha():
    with pytest.raises(ScrapeError):
        parse_html("<form action='/errors/validateCaptcha'>")


def test_urls():
    u = extract_url("mira esto https://www.amazon.es/Cosa-larga/dp/B08N5WRWNW/ref=sr_1_1?x=1 vale")
    assert ASIN_RE.search(u).group(1) == "B08N5WRWNW"
    assert extract_url("https://example.com/dp/B08N5WRWNW") is None
