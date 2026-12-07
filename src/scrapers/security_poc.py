"""Read PoC catalog metadata for current CVEs; never fetch or execute PoC code."""

import asyncio
import json
import re
from datetime import datetime
from urllib.parse import urlsplit

import httpx

from .base import BaseScraper, FetchResult
from .security import CVE_PATTERN
from ..models import ContentItem, SecurityPoCConfig, SourceType

CATALOG_RAW = "https://raw.githubusercontent.com/trickest/cve/main"
CATALOG_WEB = "https://github.com/trickest/cve/blob/main"
MAX_CATALOG_BYTES = 262_144


def catalog_links(text: str, cve: str) -> list[str]:
    """Only dedicated, CVE-named GitHub repositories in explicit PoC sections."""
    heading = re.search(r"^###\s+\[(CVE-\d{4}-\d{4,19})\]", text, re.M | re.I)
    if not heading or heading[1].upper() != cve:
        raise ValueError("PoC catalog CVE heading mismatch")
    if not re.search(r"^###\s+POC\s*$", text, re.M | re.I):
        raise ValueError("Unrecognised PoC catalog format")
    in_poc = False
    subsection = ""
    links = []
    for line in text.splitlines():
        if line.startswith("### "):
            in_poc = line[4:].strip().casefold() == "poc"
            subsection = ""
        elif line.startswith("#### "):
            subsection = line[5:].strip().casefold()
        elif in_poc and subsection in {"reference", "github"} and line.startswith("- "):
            value = line[2:].strip()
            try:
                parts = urlsplit(value)
            except ValueError:
                continue
            path = parts.path.strip("/").split("/")
            if (parts.scheme != "https" or parts.netloc != "github.com"
                    or parts.query or parts.fragment or len(path) != 2
                    or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", path[0])
                    or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", path[1])):
                continue
            if not re.search(rf"(?<![A-Za-z0-9]){re.escape(cve)}(?![A-Za-z0-9])", path[1], re.I):
                continue
            url = f"https://github.com/{path[0]}/{path[1]}"
            if url.casefold() not in {x.casefold() for x in links}:
                links.append(url)
    return links[:3]


class SecurityPoCScraper(BaseScraper):
    def __init__(self, config: SecurityPoCConfig, http_client: httpx.AsyncClient,
                 candidates: list[ContentItem]):
        super().__init__({}, http_client)
        self.settings = config
        self.candidates = candidates

    async def fetch(self, since: datetime) -> FetchResult:
        result = FetchResult()
        by_cve = {}
        # KEV and structured advisories precede contextual reporting. Recency
        # breaks ties; the bound limits catalog traffic and added LLM work.
        for item in sorted(self.candidates, key=lambda x: (
            bool(x.metadata.get("kev")), x.source_type == SourceType.SECURITY,
            x.published_at.timestamp(),
        ), reverse=True):
            if item.published_at < since:
                continue
            raw_ids = item.metadata.get("cve_ids")
            values = [item.title, *(raw_ids if isinstance(raw_ids, list) else [])]
            cves = {m.upper() for v in values if isinstance(v, str)
                    for m in CVE_PATTERN.findall(v)}
            for cve in sorted(cves):
                by_cve.setdefault(cve, item)
        semaphore = asyncio.Semaphore(4)

        async def collect(cve: str, item: ContentItem) -> None:
            async with semaphore:
                await result.collect(cve, self._lookup(cve, item))

        await asyncio.gather(*(collect(cve, item) for cve, item in
                               list(by_cve.items())[:self.settings.max_cves]))
        # Stable ordering independent of HTTP completion order.
        rank = {f"security:poc:{cve}": n for n, cve in enumerate(by_cve)}
        result.items.sort(key=lambda item: rank[item.id])
        return result

    async def _lookup(self, cve: str, context: ContentItem) -> list[ContentItem]:
        relative = f"{cve.split('-')[1]}/{cve}.md"
        async with self.client.stream("GET", f"{CATALOG_RAW}/{relative}",
                                      follow_redirects=False) as response:
            if response.status_code == 404:
                return []  # Not indexed; this does not prove absence of a PoC.
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_CATALOG_BYTES:
                    raise ValueError("PoC catalog entry exceeds byte limit")
        links = catalog_links(body.decode("utf-8"), cve)
        if not links:
            return []
        evidence = {
            "status": "unverified", "urls": links,
            "catalog_url": f"{CATALOG_WEB}/{relative}",
            "advisory_url": str(context.url), "context_title": context.title,
            "context_updated_at": context.published_at.isoformat(),
            "poc_published_at": None,
        }
        return [ContentItem(
            id=f"security:poc:{cve}", source_type=SourceType.SECURITY,
            title=f"{cve}: PoC candidate — {context.title}", url=links[0],
            content=("A public catalog lists these repositories as PoC candidates. "
                     "Code has NOT been fetched, executed, or verified. The date "
                     "belongs to current CVE coverage, NOT PoC publication.\n"
                     + json.dumps(evidence, ensure_ascii=False)
                     + "\nCVE context:\n" + (context.content or "")[:8000]),
            author="trickest/cve (catalog)", published_at=context.published_at,
            profile=self.settings.profile,
            metadata={"category": "cve-poc", "source_name": "trickest/cve",
                      "cve_ids": [cve], "poc": evidence,
                      "kev": context.metadata.get("kev", [])},
        )]
