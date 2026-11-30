"""Bounded free-source clients. No brokerage endpoints or arbitrary URL fetching."""

from typing import Protocol
from urllib.parse import urlparse
import time
import socket
import ipaddress
import httpx
import feedparser
import yfinance as yf
from .core import DomainError, config


class MarketProvider(Protocol):
    def history(self, symbol: str): ...
    def information(self, symbol: str) -> dict: ...


class YahooProvider:
    def crypto_history(self, symbol):
        """Venue candles use asset-unit volume; Yahoo crypto volume is quote turnover."""
        import json
        import pandas as pd

        coin, currency = symbol.rsplit("-", 1)
        if currency not in ("CAD", "USD"):
            raise DomainError("Unsupported crypto quote currency")
        pair = ("XBT" if coin == "BTC" else coin) + currency
        url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=1440"
        payload = json.loads(public_get(url))
        if payload.get("error"):
            raise DomainError(
                "Public exchange has no usable daily candles for this pair"
            )
        rows = next(
            (v for k, v in payload.get("result", {}).items() if k != "last"), []
        )
        if not rows:
            raise DomainError("Public exchange returned no candles")
        frame = pd.DataFrame(
            rows,
            columns=[
                "timestamp",
                "Open",
                "High",
                "Low",
                "Close",
                "vwap",
                "Volume",
                "trades",
            ],
        )
        frame.index = pd.to_datetime(frame.pop("timestamp"), unit="s", utc=True)
        frame["Adj Close"] = frame.Close
        frame.attrs.update(source="Kraken public daily OHLC", source_url=url)
        return frame

    def history(self, symbol, period="2y"):
        return yf.Ticker(symbol).history(
            period=period,
            auto_adjust=False,
            actions=True,
            timeout=20,
            raise_errors=True,
        )

    def information(self, symbol):
        return yf.Ticker(symbol).get_info()

    def search(self, query):
        return yf.Search(query, max_results=12, news_count=0, timeout=12).quotes

    def news(self, symbol):
        # yfinance 1.7's get_news uses Yahoo's unavailable POST /xhr/ncp.
        # The public GET search feed is independent and was verified in this app.
        return yf.Search(symbol, max_results=0, news_count=8, timeout=12).news

    def quote(self, symbol):
        """A timestamped minute close; never manufacture freshness from fetch time."""
        frame = yf.Ticker(symbol).history(
            period="1d", interval="1m", auto_adjust=False, actions=False,
            timeout=12, raise_errors=True,
        )
        if frame.empty:
            raise DomainError("Timestamped public quote unavailable")
        return {
            "regularMarketPrice": float(frame.Close.iloc[-1]),
            "regularMarketTime": frame.index[-1].timestamp(),
        }

    def fx(self, base, quote):
        if (base, quote) not in (("USD", "CAD"), ("CAD", "USD")):
            raise DomainError("Unsupported FX pair")
        frame = yf.Ticker(base + quote + "=X").history(
            period="5d", auto_adjust=False, timeout=15
        )
        if frame.empty:
            raise DomainError("FX reference unavailable")
        return frame.Close.iloc[-1]


def retry(call, attempts=3):
    last = None
    for attempt in range(attempts):
        try:
            time.sleep(0.4 if attempt == 0 else min(2**attempt, 4))
            return call()
        except Exception as exc:
            last = exc
    # Do not return provider response bodies, URLs with tokens, or credentials in errors.
    raise DomainError(
        f"Public provider unavailable after {attempts} attempts ({type(last).__name__})"
    ) from last


def public_https(url):
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise DomainError("Only public HTTPS sources on port 443 are supported")
    try:
        addresses = socket.getaddrinfo(parsed.hostname, 443)
    except OSError as exc:
        raise DomainError("Source hostname cannot be resolved") from exc
    if not addresses or any(
        not ipaddress.ip_address(item[4][0]).is_global for item in addresses
    ):
        raise DomainError("Private or local source addresses are not allowed")
    return url


def public_get(url, headers=None):
    public_https(url)
    # Redirects are refused: never follow an issuer URL into a private network.
    with httpx.Client(timeout=15, follow_redirects=False, headers=headers) as client:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            content = bytearray()
            for chunk in response.iter_bytes():
                content.extend(chunk)
                if len(content) > 2_000_000:
                    raise DomainError("Public evidence response exceeds 2 MB")
            return bytes(content)


def sec_submissions(cik):
    import json

    if not str(cik).isdigit() or "example.invalid" in config().sec_user_agent:
        raise DomainError(
            "SEC requires a configured descriptive User-Agent with your contact email"
        )
    url = f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json"
    return url, json.loads(
        retry(lambda: public_get(url, {"User-Agent": config().sec_user_agent}))
    )


def issuer_feed(url):
    feed = feedparser.parse(public_get(url))
    if feed.bozo:
        raise DomainError("Issuer feed could not be parsed")
    return [
        dict(
            title=e.get("title", "")[:500],
            url=e.get("link", ""),
            published=e.get("published") or e.get("updated"),
            summary=e.get("summary", "")[:1500],
        )
        for e in feed.entries[:12]
        if e.get("link", "").startswith("https://")
    ]
