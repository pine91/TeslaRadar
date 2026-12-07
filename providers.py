"""Read-only adapters for TSLA market data, macro sources and SEC EDGAR."""

import json
import math
import os
from datetime import UTC, datetime
from urllib.parse import urlparse
from urllib.error import HTTPError, URLError
from time import sleep
from urllib.request import Request, urlopen
from xml.etree import ElementTree

MARKET_URL = "https://query1.finance.yahoo.com/v8/finance/chart/TSLA?interval=60m&range=5d&includePrePost=false"
MARKET_SOURCE = "https://finance.yahoo.com/quote/TSLA/history/"
SEC_ROOT = "https://data.sec.gov"
FEEDS = {
    "Fed": ("policy", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    "ECB": ("policy", "https://www.ecb.europa.eu/rss/press.html"),
    "BBC Business": ("economy", "https://feeds.bbci.co.uk/news/business/rss.xml"),
}
METRICS = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "USD", True),
    "net_income": ("NetIncomeLoss", "USD", True),
    "cash": ("CashAndCashEquivalentsAtCarryingValue", "USD", False),
    "assets": ("Assets", "USD", False),
}
HOUR = 3600


def request(url, data=None, headers=None, retries=0, timeout=8):
    req = Request(url, data=data, headers=headers or {"User-Agent": "TeslaRadar/1.0"})
    for attempt in range(retries + 1):
        try:
            with urlopen(req, timeout=timeout) as response:
                body = response.read(20_000_001)
            if len(body) > 20_000_000:
                raise ValueError("Response too large")
            return body
        except HTTPError as error:
            if attempt == retries or error.code not in {502, 503, 504}:
                raise
        except (URLError, TimeoutError):
            if attempt == retries:
                raise
        sleep(.25 * (attempt + 1))


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).isoformat()


def market_window(points):
    """The hour label is the provider timestamp. Missing hours remain gaps."""
    points = sorted({int(ts): price for ts, price in points
                     if isinstance(price, (int, float)) and math.isfinite(price) and price > 0}.items())
    if not points:
        raise ValueError("No TSLA observations")
    end, close = points[-1]
    target = end - 6 * HOUR
    window = [(ts, price) for ts, price in points if target <= ts <= end]
    start = next((price for ts, price in window if ts == target), None)
    return {
        "symbol": "TSLA", "currency": "USD", "source": MARKET_SOURCE,
        "target": iso(target), "as_of": iso(end), "close": close, "baseline": start,
        "change_pct": round((close / start - 1) * 100, 4) if start is not None else None,
        "observations": [{"time": iso(ts), "price": price} for ts, price in window],
    }


def market():
    chart = json.loads(request(MARKET_URL, retries=1))["chart"]["result"][0]
    closes = chart["indicators"]["quote"][0]["close"]
    periods = [period for day in chart["meta"]["tradingPeriods"] for period in day]
    return market_window(
        (timestamp, price)
        for timestamp, price in zip(chart["timestamp"], closes, strict=True)
        if any(period["start"] <= timestamp < period["end"]
               and (timestamp - period["start"]) % HOUR == 0 for period in periods)
    )


def feeds(name):
    category, url = FEEDS[name]
    root = ElementTree.fromstring(request(url, retries=1))
    entries = root.findall(".//item") or root.findall(".//{*}entry")
    results = []
    for entry in entries:
        link = entry.find("{*}link")
        title = " ".join(entry.findtext("{*}title", "").split())[:280]
        href = (link.get("href") or link.text or "").strip() if link is not None else ""
        if title and urlparse(href).scheme == "https" and urlparse(href).hostname:
            results.append({
                "category": category, "source": name, "title": title, "url": href,
                "published": entry.findtext("{*}pubDate") or entry.findtext("{*}updated"),
            })
        if len(results) == 4:
            break
    if not results:
        raise ValueError("No usable feed entries")
    return results


def filing_url(accession):
    return f"https://www.sec.gov/Archives/edgar/data/1318605/{accession.replace('-', '')}/{accession}-index.html"


def extract_accounting(submissions, facts):
    recent = submissions["filings"]["recent"]
    filings = [
        {"accession": accession, "form": form, "filed": filed, "period": period,
         "url": filing_url(accession)}
        for accession, form, filed, period in zip(
            recent["accessionNumber"], recent["form"], recent["filingDate"], recent["reportDate"], strict=True
        )
        if form in {"10-Q", "10-K", "10-Q/A", "10-K/A"} and period
    ]
    if not filings:
        raise ValueError("No periodic filing")
    latest = max(filings, key=lambda f: (f["period"], f["filed"]))
    taxonomy = facts["facts"]["us-gaap"]
    metrics = {}
    for label, (concept, unit, duration) in METRICS.items():
        candidates = []
        for fact in taxonomy.get(concept, {}).get("units", {}).get(unit, []):
            if fact["end"] != latest["period"] or fact["accn"] != latest["accession"]:
                continue
            start = fact.get("start")
            if duration:
                if not start:
                    continue
                days = (datetime.fromisoformat(fact["end"]) - datetime.fromisoformat(start)).days
                if not (350 <= days <= 380 if latest["form"].startswith("10-K") else 75 <= days <= 105):
                    continue
            candidates.append(fact)
        if candidates:
            fact = candidates[0]
            metrics[label] = {"value": fact["val"], "unit": unit, "start": fact.get("start"),
                              "end": fact["end"]}
    return {**latest, "metrics": metrics}


def accounting():
    user_agent = os.environ.get("SEC_USER_AGENT")
    if not user_agent:
        raise ValueError("SEC_USER_AGENT에 연락 가능한 이메일을 설정하세요")
    headers = {"User-Agent": user_agent}
    submissions = json.loads(request(f"{SEC_ROOT}/submissions/CIK0001318605.json", headers=headers, retries=1))
    facts = json.loads(request(f"{SEC_ROOT}/api/xbrl/companyfacts/CIK0001318605.json", headers=headers, retries=1))
    return extract_accounting(submissions, facts)


def demo_sources():
    end = int(datetime(2026, 1, 5, 20, 30, tzinfo=UTC).timestamp())
    quote = market_window((end - (6 - index) * HOUR, price) for index, price in enumerate(
        [245.20, 244.10, 246.60, 248.25, 247.72, 249.42, 251.10]
    ))
    quote["source"] = None
    news = [
        {"category": "economy", "source": "샘플", "title": "세계 제조업 수요가 둔화하는 가상 시나리오",
         "published": "2026-01-05", "url": None},
        {"category": "policy", "source": "샘플", "title": "중앙은행이 정책금리를 동결하는 가상 시나리오",
         "published": "2026-01-05", "url": None},
    ]
    filing = {
        "form": "10-Q", "filed": "2025-10-24", "period": "2025-09-30", "url": None,
        "metrics": {
            "revenue": {"value": 25_400_000_000, "unit": "USD", "start": "2025-07-01", "end": "2025-09-30"},
            "net_income": {"value": 1_350_000_000, "unit": "USD", "start": "2025-07-01", "end": "2025-09-30"},
            "cash": {"value": 16_900_000_000, "unit": "USD", "start": None, "end": "2025-09-30"},
            "assets": {"value": 125_000_000_000, "unit": "USD", "start": None, "end": "2025-09-30"},
        },
    }
    return quote, news, filing
