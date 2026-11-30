import asyncio
import json
from datetime import datetime, timezone

import httpx

from src.models import ContentItem, SecuritySourceConfig, SourceType
from src.scrapers.security import ADVISORIES_URL, KEV_URL, SecurityScraper


SINCE = datetime(2026, 11, 30, 6, tzinfo=timezone.utc)
KEV = {
    "cveID": "CVE-2026-12345", "dateAdded": "2026-11-30",
    "vulnerabilityName": "Example flaw", "requiredAction": "Apply vendor update",
    "notes": "https://vendor.example/advisory", "product": "Example",
}


def advisory(**overrides):
    return {
        "ghsa_id": "GHSA-test-test-test", "cve_id": KEV["cveID"],
        "summary": "Example flaw", "description": "Description",
        "html_url": "https://github.com/advisories/GHSA-test-test-test",
        "repository_advisory_url": "https://github.com/vendor/project/security/advisories/GHSA-test-test-test",
        "published_at": "2026-11-01T00:00:00Z",
        "updated_at": "2026-11-30T06:01:00Z", "withdrawn_at": None,
        "vulnerabilities": [{"package": {"ecosystem": "pip", "name": "example"},
                             "vulnerable_version_range": "<1", "first_patched_version": "1"}],
        **overrides,
    }


def test_kev_fallback_boundary_day_pagination_and_cross_source_evidence():
    requests = []

    def handler(request):
        requests.append(request)
        if str(request.url) == KEV_URL:
            return httpx.Response(403)
        if request.url.host == "raw.githubusercontent.com":
            assert "Authorization" not in request.headers
            return httpx.Response(200, json={"vulnerabilities": [KEV]})
        assert str(request.url).startswith(ADVISORIES_URL)
        assert request.url.params["ecosystem"] == "pip"
        assert request.url.params["modified"].startswith(">=2026-11-30")
        if "after" not in request.url.params:
            return httpx.Response(200, json=[advisory()], headers={
                "Link": '<https://api.github.com/advisories?after=next>; rel="next"'
            })
        return httpx.Response(200, json=[advisory(), advisory(withdrawn_at="2026-11-30T08:00:00Z")])

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            scraper = SecurityScraper(SecuritySourceConfig(enabled=True, ecosystems=["pip"]), client)
            result = await scraper.fetch(SINCE)
            assert result.status == "success"
            assert len(result.items) == 2
            assert str(result.items[1].url).startswith("https://github.com/advisories/")
            assert json.loads(result.items[1].content)["vulnerabilities"][0]["first_patched_version"] == "1"
            rss = ContentItem(id="rss:example", source_type=SourceType.RSS,
                              title=KEV["cveID"], url="https://example.com/article",
                              published_at=SINCE, content="Context")
            scraper.annotate_kev([rss])
            assert rss.metadata["kev"] == [KEV]
            assert rss.content.startswith("CISA KEV confirms known exploitation")
    asyncio.run(run())


def test_kev_failure_preserves_github_advisories():
    def handler(request):
        if request.url.host == "api.github.com":
            return httpx.Response(200, json=[advisory()])
        return httpx.Response(503)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            scraper = SecurityScraper(SecuritySourceConfig(ecosystems=["pip"]), client)
            result = await scraper.fetch(SINCE)
            assert result.status == "partial_failure"
            assert "CISA KEV" in result.failures
            assert len(result.items) == 1
            scraper.annotate_kev(result.items)
            assert "kev" not in result.items[0].metadata
    asyncio.run(run())


def test_page_limit_is_reported_instead_of_silent_truncation():
    def handler(request):
        return httpx.Response(200, json=[advisory()], headers={
            "Link": '<https://api.github.com/advisories?after=next>; rel="next"'
        })

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            scraper = SecurityScraper(SecuritySourceConfig(
                kev_enabled=False, ecosystems=["pip"], max_pages_per_ecosystem=1), client)
            result = await scraper.fetch(SINCE)
            assert result.status == "failure"
            assert "page limit" in result.failures["GitHub Advisories/pip"]
    asyncio.run(run())
