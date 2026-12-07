"""Index official filing and monetary policy text, or import curated local files."""

import argparse
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit

import store
from providers import SEC_ROOT, feeds, request

PARAGRAPHS = {"p", "li", "div", "h1", "h2", "h3", "h4", "b", "strong"}
HEADINGS = {"h1", "h2", "h3", "h4", "b", "strong"}
IGNORED = {"script", "style", "nav", "footer", "header", "ix:hidden", "ix:header", "table"}
MAX_PASSAGES = 2500


class DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks = []
        self.parts = []
        self.ignored = []
        self.section = "본문"
        self.fragment = ""
        self.heading = False

    def flush(self):
        value = " ".join("".join(self.parts).split())
        self.parts.clear()
        if not value:
            return
        if self.heading and len(value) <= 160:
            self.section = value
        elif len(value) >= 45:
            for match in re.finditer(r"\S.{0,1099}(?=\s|$)|\S{1,1100}", value):
                if match.group().strip():
                    self.blocks.append((self.section, self.fragment, match.group().strip()))

    def handle_starttag(self, tag, attrs):
        if tag in IGNORED:
            if not self.ignored:
                self.flush()
            self.ignored.append(tag)
            return
        if self.ignored:
            return
        anchor = dict(attrs).get("id") or (dict(attrs).get("name") if tag == "a" else None)
        if tag in PARAGRAPHS or anchor:
            self.flush()
            if anchor:
                self.fragment = anchor
            self.heading = tag in HEADINGS

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
            return
        if tag in PARAGRAPHS:
            self.flush()
            self.heading = False

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def parse_document(html):
    parser = DocumentParser()
    parser.feed(html)
    parser.close()
    parser.flush()
    return parser.blocks[:MAX_PASSAGES]


def require_https(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("A valid HTTPS source URL is required")
    return url


def index_html(owner, title, url, html):
    require_https(url)
    passages = parse_document(html)
    if not passages:
        raise ValueError("No readable paragraphs")
    store.save_document(owner, title, url, passages)
    return len(passages)


def decode_html(body):
    if b"\x00" in body[:1024] or not re.search(br"<(?:!doctype\s+html|html\b)", body[:4096], re.I):
        raise ValueError("Source did not return an HTML article")
    return body.decode("utf-8", errors="replace").replace("\x00", "")


def official_sources():
    contact = os.environ.get("SEC_USER_AGENT")
    if not contact:
        raise ValueError("Set SEC_USER_AGENT before ingesting official documents")
    headers = {"User-Agent": contact}
    recent = json.loads(request(f"{SEC_ROOT}/submissions/CIK0001318605.json",
                                headers=headers, retries=1))["filings"]["recent"]
    columns = ("accessionNumber", "form", "filingDate", "reportDate", "primaryDocument")
    filings = list(zip(*(recent[column] for column in columns), strict=True))
    selected = set()
    for accession, form, filed, period, filename in filings:
        if form not in {"10-K", "10-Q"} or form in selected or not filename or not period:
            continue
        selected.add(form)
        path = f"{accession.replace('-', '')}/{quote(filename, safe='')}"
        yield f"Tesla {form} · {period} · {filed}", f"https://www.sec.gov/Archives/edgar/data/1318605/{path}", headers
        if len(selected) == 2:
            break
    for source, hosts in {"Fed": {"www.federalreserve.gov"}, "ECB": {"www.ecb.europa.eu"}}.items():
        for item in feeds(source):
            parsed = urlsplit(item["url"])
            if parsed.hostname in hosts and parsed.path.lower().endswith((".html", ".htm")):
                yield item["title"], item["url"], None


def load_manifest(filename):
    manifest = Path(filename).resolve()
    for document in json.loads(manifest.read_text()):
        html = (manifest.parent / document["file"]).read_text()
        count = index_html(document.get("owner", "public"), document["title"], document["url"], html)
        print(f"{document['title']} · {count} passages")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--official", action="store_true")
    modes.add_argument("--manifest")
    args = parser.parse_args()
    store.initialize()
    if args.manifest:
        load_manifest(args.manifest)
        return
    failures = 0
    for title, url, headers in official_sources():
        try:
            count = index_html("public", title, url, decode_html(request(url, headers=headers, retries=1)))
            print(f"{title} · {count} passages")
        except (OSError, ValueError) as error:
            failures += 1
            print(f"{title} · {type(error).__name__}")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
