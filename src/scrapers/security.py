"""CISA KEV, GitHub-reviewed advisories and Microsoft vendor advisories."""

import asyncio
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
MSRC_URL = "https://api.msrc.microsoft.com/sug/v2.0/en-US/vulnerability"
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
        if self.settings.msrc_enabled:
            msrc = await self._fetch_msrc(since)
            result.items.extend(msrc.items)
            result.failures.update(msrc.failures)
            result.successful += msrc.successful
        # A GHSA can affect several ecosystems. Preserve one item per advisory.
        result.items = list({item.id: item for item in result.items}.values())
        return result

    async def _msrc_request(self, params: dict) -> httpx.Response:
        for attempt in range(2):
            try:
                response = await self.client.get(
                    MSRC_URL, params=params, headers={"Accept": "application/json"},
                    timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=False,
                )
                response.raise_for_status()
                return response
            except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as exc:
                if attempt or (isinstance(exc, httpx.HTTPStatusError)
                               and exc.response.status_code < 500):
                    raise
                await asyncio.sleep(1)

    def _msrc_item(self, row: dict, since: datetime) -> ContentItem | None:
        cve = row["cveNumber"]
        if not isinstance(cve, str) or not CVE_PATTERN.fullmatch(cve):
            raise ValueError("Invalid MSRC CVE identifier")
        cve = cve.upper()
        title = row["cveTitle"]
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Missing MSRC advisory title")
        released = parse_time(row["releaseDate"])
        revised = parse_time(row.get("latestRevisionDate") or row["releaseDate"])
        stamp = max(released, revised).astimezone(timezone.utc)
        if stamp < since:
            return None
        url = f"https://msrc.microsoft.com/update-guide/vulnerability/{cve}"
        return ContentItem(
            id=f"security:msrc:{cve}", source_type=SourceType.SECURITY,
            title=f"{cve}: {title}", url=url, published_at=stamp,
            content=("Microsoft vendor advisory. releaseDate is publication; "
                     "latestRevisionDate is revision, not a new disclosure. "
                     "exploited is Microsoft's assessment, not CISA KEV membership.\n"
                     + json.dumps(row, ensure_ascii=False)),
            author="Microsoft Security Update Guide", profile=self.settings.profile,
            metadata={"category": "cve", "source_name": "Microsoft SUG",
                      "cve_ids": [cve], "advisory_url": url,
                      "msrc": {"severity": row.get("severity"),
                               "exploited": row.get("exploited"),
                               "base_score": row.get("baseScore"),
                               "published_at": released.isoformat(),
                               "updated_at": revised.isoformat()}},
        )

    async def _fetch_msrc(self, since: datetime) -> FetchResult:
        result = FetchResult()
        stamp = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        params = {"$filter": f"releaseDate ge {stamp} or latestRevisionDate ge {stamp}",
                  # Bulk edits of old CVEs must not displace new disclosures.
                  "$orderby": "releaseDate desc", "$top": 100, "$skip": 0,
                  "$count": "true"}
        seen, emitted = set(), set()
        for page in range(1, self.settings.msrc_max_pages + 1):
            try:
                response = await self._msrc_request(params)
                payload = response.json()
                rows = payload["value"]
                if not isinstance(rows, list):
                    raise ValueError("Invalid MSRC value array")
                count = payload.get("@odata.count")
                if count is not None and (type(count) is not int or count < 0):
                    raise ValueError("Invalid MSRC total count")
            except Exception as exc:
                result.fail(f"MSRC/page:{page}", exc)
                return result
            page_ids, valid = set(), 0
            for index, row in enumerate(rows, 1):
                try:
                    item = self._msrc_item(row, since)
                    identity = row["cveNumber"].upper()
                    page_ids.add(identity)
                    valid += 1
                    if item and identity not in emitted:
                        result.items.append(item)
                        emitted.add(identity)
                except Exception as exc:
                    result.fail(f"MSRC/page:{page}/entry:{index}", exc)
            if page_ids and page_ids <= seen:
                result.fail("MSRC", ValueError("MSRC pagination made no progress"))
                return result
            seen.update(page_ids)
            params["$skip"] += len(rows)
            if count is not None and count < params["$skip"]:
                result.fail("MSRC", ValueError("MSRC total count contradicts page size"))
                return result
            more = (bool(payload.get("@odata.nextLink"))
                    or (count > params["$skip"] if count is not None
                        else len(rows) == params["$top"]))
            if not rows:
                if more:
                    result.fail("MSRC", ValueError("MSRC empty page with continuation"))
                    return result
            result.successful += int(not rows or valid > 0)
            if not more:
                return result
            # Only advance our offset on the fixed Microsoft endpoint; never
            # follow a URL supplied in @odata.nextLink.
        result.fail("MSRC", ValueError("MSRC page limit reached; increase msrc_max_pages"))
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
