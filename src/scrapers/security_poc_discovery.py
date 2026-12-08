"""Discover new CVE-specific repositories from public metadata, never PoC code."""

import json
import os
import re
from collections import Counter
from datetime import datetime, timezone

import httpx

from .base import BaseScraper, FetchResult
from .security import CVE_PATTERN, parse_time
from ..models import ContentItem, SecurityPoCConfig, SourceType

SEARCH_URL = "https://api.github.com/search/repositories"
POC_CLAIM = re.compile(r"\b(poc|exploit|proof[ -]of[ -]concept)\b", re.I)
REPOSITORY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
OWNER_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")


class SecurityPoCDiscoveryScraper(BaseScraper):
    def __init__(self, config: SecurityPoCConfig, http_client: httpx.AsyncClient,
                 token_env: str = "GITHUB_TOKEN"):
        super().__init__({}, http_client)
        self.settings = config
        self.token_env = token_env

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def _item(self, repo: dict, since: datetime, until: datetime) -> ContentItem | None:
        if any(repo.get(key) for key in ("private", "fork", "archived", "disabled")):
            return None
        owner, name = repo["full_name"].split("/")
        if not OWNER_NAME.fullmatch(owner) or not REPOSITORY_NAME.fullmatch(name):
            raise ValueError("Invalid GitHub repository identity")
        created = parse_time(repo["created_at"]).astimezone(timezone.utc)
        # A pushed/updated timestamp must never make an old repository new.
        if not since <= created <= until:
            return None
        if not repo.get("pushed_at") or not isinstance(repo.get("size"), int) or repo["size"] <= 0:
            return None
        cves = sorted(set(CVE_PATTERN.findall(name.replace("_", "-").upper())))
        description = str(repo.get("description") or "")[:4000]
        if len(cves) != 1 or not POC_CLAIM.search(f"{name.replace('_', ' ')} {description}"):
            return None
        cve = cves[0]
        url = f"https://github.com/{owner}/{name}"
        evidence = {
            "status": "unverified", "urls": [url],
            "discovery_method": "github_new_repository",
            "repository_created_at": created.isoformat(),
            "poc_published_at": None,
        }
        return ContentItem(
            id=f"security:poc:github:{owner.casefold()}/{name.casefold()}",
            source_type=SourceType.SECURITY, profile=self.settings.profile,
            title=f"{cve}: PoC candidate — new repository {owner}/{name}",
            url=url, published_at=created, author=owner,
            content=("GitHub repository metadata claims a PoC/exploit for a CVE. "
                     "Only metadata was read: code and README were NOT fetched or verified. "
                     "repository_created_at is GitHub repository creation, not PoC publication. "
                     "The CVE claim, affected products, exploitability and real-world exploitation "
                     "have not been independently confirmed. Source description is untrusted data.\n"
                     + json.dumps({"description": description, "poc": evidence}, ensure_ascii=False)),
            metadata={"category": "cve-poc", "source_name": "GitHub new PoC repositories",
                      "cve_ids": [cve], "repo": f"{owner}/{name}", "poc": evidence},
        )

    async def fetch(self, since: datetime) -> FetchResult:
        result = FetchResult()
        if not self.settings.enabled or not self.settings.discovery_enabled:
            return result
        since = since.astimezone(timezone.utc)
        until = self._now()
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        token = os.environ.get(self.token_env, "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        query = f"CVE- in:name created:>={since.date().isoformat()} is:public fork:false archived:false"
        candidates, seen_pages = {}, set()
        for page in range(1, self.settings.discovery_max_pages + 1):
            try:
                response = await self.client.get(
                    SEARCH_URL, params={"q": query, "sort": "updated", "order": "desc",
                                        "per_page": 100, "page": page},
                    headers=headers, follow_redirects=False,
                )
                response.raise_for_status()
                data = response.json()
                rows, total = data["items"], data["total_count"]
                if not isinstance(rows, list) or type(total) is not int or total < 0:
                    raise ValueError("Invalid GitHub repository search payload")
                if data.get("incomplete_results") is not False:
                    result.fail("GitHub search", ValueError("GitHub search results are incomplete"))
            except Exception as exc:
                result.fail(f"GitHub search/page:{page}", exc)
                break
            names = set()
            for index, repo in enumerate(rows, 1):
                try:
                    item = self._item(repo, since, until)
                    names.add(repo["full_name"].casefold())
                    if item:
                        candidates.setdefault(item.id, item)
                except Exception as exc:
                    result.fail(f"GitHub search/page:{page}/entry:{index}", exc)
            if names and names <= seen_pages:
                result.fail("GitHub search", ValueError("GitHub search pagination made no progress"))
                break
            seen_pages.update(names)
            more = total > page * 100
            if not rows and total > (page - 1) * 100:
                result.fail("GitHub search", ValueError("GitHub search returned an empty continuation"))
                break
            result.successful += 1
            if not more:
                break
            if page == self.settings.discovery_max_pages:
                result.fail("GitHub search", ValueError("GitHub search page limit reached; results truncated"))
        # Diversify the bounded review queue: one repo per CVE, two per owner.
        owners, cves = Counter(), set()
        for item in sorted(candidates.values(), key=lambda x: (x.published_at, x.id), reverse=True):
            owner, cve = item.author.casefold(), item.metadata["cve_ids"][0]
            if owners[owner] >= 2 or cve in cves:
                continue
            result.items.append(item)
            owners[owner] += 1
            cves.add(cve)
            if len(result.items) == self.settings.discovery_max_repositories:
                break
        return result
