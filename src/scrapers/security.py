"""CISA KEV and GitHub-reviewed security advisories."""

import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx

from .base import BaseScraper, FetchResult
from ..models import ContentItem, SecuritySourceConfig, SourceType


KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
KEV_MIRROR = "https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json"
ADVISORIES_URL = "https://api.github.com/advisories"
CVE_PATTERN = re.compile(r"\bCVE-\d{4}-\d{4,19}\b", re.IGNORECASE)


def parse_time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp


class SecurityScraper(BaseScraper):
    def __init__(self, config: SecuritySourceConfig, http_client: httpx.AsyncClient):
        super().__init__({}, http_client)
        self.settings = config
        self.kev: dict[str, dict] = {}

    async def fetch(self, since: datetime) -> FetchResult:
        result = FetchResult()
        if self.settings.kev_enabled:
            await result.collect("CISA KEV", self._fetch_kev(since))
        if self.settings.github_advisories_enabled:
            for ecosystem in dict.fromkeys(self.settings.ecosystems):
                await result.collect(
                    f"GitHub Advisories/{ecosystem}",
                    self._fetch_advisories(ecosystem, since),
                )
        # A GHSA can affect several ecosystems. Preserve one item per advisory.
        result.items = list({item.id: item for item in result.items}.values())
        return result

    async def _fetch_kev(self, since: datetime) -> list[ContentItem]:
        try:
            response = await self.client.get(KEV_URL)
            response.raise_for_status()
            records = response.json()["vulnerabilities"]
        except (httpx.HTTPError, ValueError, KeyError):
            # CISA also maintains this public mirror for clients blocked by its CDN.
            try:
                response = await self.client.get(KEV_MIRROR)
                response.raise_for_status()
                records = response.json()["vulnerabilities"]
            except Exception as mirror_error:
                raise RuntimeError("CISA KEV and official mirror unavailable") from mirror_error
        self.kev = {entry["cveID"].upper(): entry for entry in records}
        items = []
        for cve, entry in self.kev.items():
            added = parse_time(entry["dateAdded"])
            # KEV additions have day precision. Include the boundary day.
            if added.date() < since.astimezone(timezone.utc).date():
                continue
            items.append(ContentItem(
                id=f"security:kev:{cve}", source_type=SourceType.SECURITY,
                title=f"{cve}: {entry['vulnerabilityName']}",
                url=f"https://www.cisa.gov/known-exploited-vulnerabilities-catalog?search_api_fulltext={cve}",
                content="CISA confirms known exploitation. dateAdded is the catalog addition date, not the disclosure date.\n" + json.dumps(entry, ensure_ascii=False),
                author="CISA KEV", published_at=added,
                profile=self.settings.profile,
                metadata={"category": "cve", "cve_ids": [cve], "kev": [entry]},
            ))
        return items

    async def _fetch_advisories(self, ecosystem: str, since: datetime) -> list[ContentItem]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        token = os.environ.get(self.settings.token_env, "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        params = {
            "ecosystem": ecosystem, "type": "reviewed", "is_withdrawn": "false",
            "modified": f">={since.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
            "sort": "updated", "direction": "desc", "per_page": 100,
        }
        items = []
        cursor = None
        for _ in range(self.settings.max_pages_per_ecosystem):
            if cursor:
                params["after"] = cursor
            response = await self.client.get(ADVISORIES_URL, params=params, headers=headers)
            response.raise_for_status()
            for advisory in response.json():
                if advisory.get("withdrawn_at"):
                    continue
                updated = parse_time(advisory.get("updated_at") or advisory["published_at"])
                if updated < since:
                    continue
                ghsa = advisory["ghsa_id"]
                items.append(ContentItem(
                    id=f"security:ghsa:{ghsa}", source_type=SourceType.SECURITY,
                    title=f"{advisory.get('cve_id') or ghsa}: {advisory['summary']}",
                    url=advisory["html_url"],
                    content=json.dumps({key: advisory.get(key) for key in (
                        "cve_id", "ghsa_id", "severity", "published_at", "updated_at",
                        "vulnerabilities", "references", "cvss_severities", "epss", "description",
                    )}, ensure_ascii=False),
                    author="GitHub Advisory Database", published_at=updated,
                    profile=self.settings.profile,
                    metadata={"category": "cve", "ecosystem": ecosystem,
                              "security_packages": [v["package"] for v in (advisory.get("vulnerabilities") or []) if isinstance(v, dict) and isinstance(v.get("package"), dict)],
                              "cve_ids": [advisory["cve_id"]] if advisory.get("cve_id") else [],
                              "advisory_url": advisory["html_url"]},
                ))
            # Follow only GitHub's cursor, never an arbitrary authenticated URL.
            next_url = response.links.get("next", {}).get("url")
            if not next_url:
                return items
            cursor = parse_qs(urlsplit(next_url).query).get("after", [None])[0]
            if not cursor:
                raise ValueError("GitHub advisory pagination has no cursor")
        raise ValueError(f"GitHub advisory page limit reached for {ecosystem}; increase max_pages_per_ecosystem")

    def annotate_kev(self, items: list[ContentItem]) -> None:
        for item in items:
            cves = set(CVE_PATTERN.findall(f"{item.title}\n{item.content or ''}".upper()))
            matches = [self.kev[cve] for cve in sorted(cves) if cve in self.kev]
            if matches:
                item.metadata["kev"] = matches
                item.content = "CISA KEV confirms known exploitation for these CVEs:\n" + json.dumps(matches, ensure_ascii=False) + "\n" + (item.content or "")
