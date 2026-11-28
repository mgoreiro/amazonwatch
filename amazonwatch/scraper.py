from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENTS = [
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
]

URL_RE = re.compile(r"https?://[^\s<>]+", re.I)
ASIN_RE = re.compile(r"/(?:dp|gp/product|gp/aw/d|product|d)/([A-Z0-9]{10})(?:[/?#]|$)", re.I)
SHORT_HOSTS = ("amzn.to", "amzn.eu", "amzn.com", "a.co")

PRICE_SELECTORS = [
    "#corePrice_feature_div .a-price .a-offscreen",
    "#corePriceDisplay_desktop_feature_div .priceToPay .a-offscreen",
    ".priceToPay .a-offscreen",
    "#apex_desktop .a-price .a-offscreen",
    "#priceblock_ourprice",
    "#priceblock_dealprice",
    "#price_inside_buybox",
    "#newBuyBoxPrice",
    "#buybox .a-price .a-offscreen",
    "#corePrice_desktop .a-price .a-offscreen",
]


class ScrapeError(Exception):
    pass


def check_blocked(html: str) -> None:
    low = html.lower()
    if "validatecaptcha" in low or "type the characters you see" in low or "api-services-support@amazon" in low:
        raise ScrapeError("Amazon ha pedido un captcha (bloqueo anti-bots)")
    if "triggerinterstitialchallenge" in low or "bm-verify" in low:
        raise ScrapeError("Amazon ha respondido con un desafío anti-bots (prueba más tarde o desde otra red)")


@dataclass
class Product:
    asin: str
    domain: str
    title: str
    price: Optional[float]  # None = sin precio / no disponible
    currency: str


def extract_url(text: str) -> Optional[str]:
    for m in URL_RE.finditer(text):
        url = m.group(0).rstrip(").,;")
        host = (urlparse(url).hostname or "").lower()
        if "amazon." in host or host in SHORT_HOSTS:
            return url
    return None


def parse_price(text: str) -> Tuple[Optional[float], str]:
    """'1.234,56 €' / '$1,234.56' / 'EUR 12,99' -> (valor, símbolo)."""
    m = re.search(r"\d[\d.,\s ]*\d|\d", text)
    if not m:
        return None, ""
    num = re.sub(r"[\s ]", "", m.group(0))
    currency = (text[: m.start()] + text[m.end():]).strip("  ")
    if "," in num and "." in num:
        dec = "," if num.rfind(",") > num.rfind(".") else "."
    elif "," in num or "." in num:
        sep = "," if "," in num else "."
        tail = num.rsplit(sep, 1)[1]
        # un solo separador con 3 dígitos detrás => miles ("1.234"); si no, decimal
        dec = sep if (num.count(sep) == 1 and len(tail) != 3) else ""
    else:
        dec = ""
    if dec:
        thousands = "." if dec == "," else ","
        num = num.replace(thousands, "").replace(dec, ".")
    else:
        num = num.replace(",", "").replace(".", "")
    try:
        return float(num), currency
    except ValueError:
        return None, currency


def parse_html(html: str) -> Tuple[str, Optional[float], str]:
    soup = BeautifulSoup(html, "html.parser")
    check_blocked(html)
    t = soup.select_one("#productTitle")
    if not t:
        raise ScrapeError("No se encontró el título del producto (¿página distinta o bloqueo?)")
    title = " ".join(t.get_text().split())
    for sel in PRICE_SELECTORS:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            price, cur = parse_price(el.get_text(strip=True))
            if price is not None:
                return title, price, cur
    return title, None, ""


@dataclass
class Result:
    asin: str
    title: str
    price: Optional[float]
    currency: str


def parse_search(html: str, limit: int = 5) -> list:
    check_blocked(html)
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for div in soup.select("div[data-asin]"):
        asin = (div.get("data-asin") or "").strip().upper()
        if len(asin) != 10 or asin in seen:
            continue
        h2 = div.select_one("h2")
        if not h2:
            continue
        if div.select_one(".puis-sponsored-label-text, [aria-label*='Sponsored'], [aria-label*='Patrocinado']"):
            continue
        seen.add(asin)
        price, cur = None, ""
        el = div.select_one(".a-price .a-offscreen")
        if el:
            price, cur = parse_price(el.get_text(strip=True))
        out.append(Result(asin, " ".join(h2.get_text().split()), price, cur))
        if len(out) >= limit:
            break
    return out


class Scraper:
    def __init__(self) -> None:
        self.client = httpx.Client(follow_redirects=True, timeout=25)

    def _headers(self) -> dict:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.7",
            "Upgrade-Insecure-Requests": "1",
        }

    def resolve(self, url: str) -> Tuple[str, str]:
        """Devuelve (asin, dominio) siguiendo enlaces cortos si hace falta."""
        host = (urlparse(url).hostname or "").lower()
        if host in SHORT_HOSTS:
            try:
                url = str(self.client.get(url, headers=self._headers()).url)
            except httpx.HTTPError as e:
                raise ScrapeError(f"No se pudo resolver el enlace corto: {e}")
            host = (urlparse(url).hostname or "").lower()
        m = ASIN_RE.search(urlparse(url).path + "/")
        if not m or "amazon." not in host:
            raise ScrapeError("No he podido encontrar el ASIN en el enlace")
        domain = host[4:] if host.startswith("www.") else host
        return m.group(1).upper(), domain

    def fetch(self, asin: str, domain: str) -> Product:
        url = f"https://www.{domain}/dp/{asin}"
        try:
            r = self.client.get(url, headers=self._headers())
        except httpx.HTTPError as e:
            raise ScrapeError(f"Error de red: {e}")
        if r.status_code == 404:
            raise ScrapeError("Producto no encontrado (404)")
        if r.status_code != 200:
            raise ScrapeError(f"Amazon respondió HTTP {r.status_code}")
        title, price, cur = parse_html(r.text)
        return Product(asin, domain, title, price, cur)

    def search(self, domain: str, query: str, limit: int = 5) -> list:
        try:
            r = self.client.get(f"https://www.{domain}/s", params={"k": query}, headers=self._headers())
        except httpx.HTTPError as e:
            raise ScrapeError(f"Error de red: {e}")
        if r.status_code != 200:
            raise ScrapeError(f"Amazon respondió HTTP {r.status_code}")
        return parse_search(r.text, limit)
