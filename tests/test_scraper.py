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


def test_search():
    from amazonwatch.scraper import parse_search
    html = """
    <div data-asin="B08N5WRWNW"><h2><span>Producto A</span></h2><span class="a-price"><span class="a-offscreen">1.299,00 €</span></span></div>
    <div data-asin="B000000001"><span class="puis-sponsored-label-text">Patrocinado</span><h2>Anuncio</h2></div>
    <div data-asin=""><h2>vacío</h2></div>
    <div data-asin="B000000002"><h2>Producto B</h2></div>
    """
    r = parse_search(html)
    assert [x.asin for x in r] == ["B08N5WRWNW", "B000000002"]
    assert r[0].price == 1299.0 and r[1].price is None


def test_challenge():
    from amazonwatch.scraper import parse_search
    with pytest.raises(ScrapeError):
        parse_search("<script>function triggerInterstitialChallenge(){}</script>")
    with pytest.raises(ScrapeError):
        parse_html("<script>x='bm-verify'</script>")


def test_vision_gemini(monkeypatch):
    from amazonwatch import config, vision
    monkeypatch.setattr(config, "GEMINI_API_KEY", "k")
    monkeypatch.setattr(config, "VISION_PROVIDER", "auto")
    assert vision.provider() == "gemini"

    class R:
        status_code = 200
        text = ""
        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": '```{"query": "Sony WH-1000XM5", "description": "auriculares"}```'}]}}]}

    seen = {}
    def fake_post(url, json, headers, timeout):
        seen.update(url=url, headers=headers, body=json)
        return R()
    monkeypatch.setattr(vision.httpx, "post", fake_post)
    out = vision.identify(b"img", "negro")
    assert out["query"] == "Sony WH-1000XM5"
    assert seen["headers"]["x-goog-api-key"] == "k" and "negro" in seen["body"]["contents"][0]["parts"][1]["text"]


def test_vision_provider_selection(monkeypatch):
    from amazonwatch import config, vision
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "a")
    monkeypatch.setattr(config, "VISION_PROVIDER", "auto")
    assert vision.provider() == "anthropic"
    monkeypatch.setattr(config, "VISION_PROVIDER", "gemini")
    assert vision.provider() == "" and not vision.enabled()
