import asyncio
from datetime import datetime, timezone

import httpx
import pytest
from unittest.mock import AsyncMock

from src.models import SecuritySourceConfig
from src.scrapers.security import SecurityScraper

URL = "https://api.msrc.microsoft.com/sug/v2.0/en-US/vulnerability"
CVE = "CVE-2026-145693"
SINCE = datetime(2026, 12, 6, 5, 30, 51, tzinfo=timezone.utc)


def advisory(**overrides):
    return {
        "cveNumber": CVE,
        "cveTitle": "Microsoft Exchange Server Spoofing Vulnerability",
        "releaseDate": "2026-12-06T08:00:00-08:00",
        "latestRevisionDate": "2026-12-06T08:00:00-08:00",
        "severity": "Critical", "exploited": "Yes", "baseScore": "9.3",
        "description": "Fixture: vendor advisory with emergency mitigation.",
        **overrides,
    }


def fetch(handler, **overrides):
    async def run():
        cfg = SecuritySourceConfig(**({"enabled": True, "kev_enabled": False,
            "github_advisories_enabled": False, "msrc_enabled": True} | overrides))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await SecurityScraper(cfg, client).fetch(SINCE)
    return asyncio.run(run())


def test_exchange_zero_day_enters_security_collection_without_rss_or_cvrf(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "fixture-token-must-not-reach-msrc")
    requests = []

    def handler(request):
        requests.append(request)
        assert str(request.url).startswith(URL)
        assert "Authorization" not in request.headers
        assert request.url.params["$orderby"] == "releaseDate desc"
        return httpx.Response(200, json={"value": [advisory()], "@odata.count": 1})

    result = fetch(handler)
    assert len(result.items) == 1, "Configured Microsoft CVE must reach AI input"
    item = result.items[0]
    assert item.metadata["cve_ids"] == [CVE]
    assert item.profile == "security-radar" and result.status == "success"
    assert item.published_at == datetime(2026, 12, 6, 16, tzinfo=timezone.utc)
    assert item.metadata["msrc"]["exploited"] == "Yes"
    assert item.metadata["msrc"]["base_score"] == "9.3"
    assert CVE in str(item.url) and "msrc.microsoft.com" in str(item.url)
    assert len(requests) == 1


def test_revision_window_and_original_publication_are_distinct():
    def handler(request):
        assert "releaseDate ge" in request.url.params["$filter"]
        assert "latestRevisionDate ge" in request.url.params["$filter"]
        return httpx.Response(200, json={"value": [
            advisory(releaseDate="2026-01-01T00:00:00Z"),
            advisory(cveNumber="CVE-2026-10001", releaseDate="2026-01-01T00:00:00Z",
                     latestRevisionDate="2026-01-02T00:00:00Z"),
        ]})
    result = fetch(handler)
    assert len(result.items) == 1
    assert result.items[0].metadata["msrc"]["published_at"].startswith("2026-01-01")
    assert result.items[0].metadata["msrc"]["updated_at"].startswith("2026-12-06")


def test_pagination_never_follows_upstream_url_and_keeps_each_cve_once():
    skips = []

    def handler(request):
        assert request.url.host == "api.msrc.microsoft.com"
        skip = int(request.url.params["$skip"])
        skips.append(skip)
        if skip == 0:
            return httpx.Response(200, json={"value": [advisory()], "@odata.count": 2,
                "@odata.nextLink": "https://untrusted.example/internal"})
        return httpx.Response(200, json={"value": [advisory(cveNumber="CVE-2026-10002")],
                                        "@odata.count": 2})
    result = fetch(handler)
    assert result.status == "success" and len(result.items) == 2
    assert skips == [0, 1]


@pytest.mark.parametrize("count,status", [(100, "success"), (101, "partial_failure")])
def test_page_cap_preserves_records_and_reports_truncation(count, status):
    rows = [advisory()] + [advisory(cveNumber=f"CVE-2026-{10000+n}") for n in range(99)]
    result = fetch(lambda r: httpx.Response(200, json={"value": rows, "@odata.count": count}),
                   msrc_max_pages=1)
    assert len(result.items) == 100 and result.status == status
    assert result.items[0].metadata["cve_ids"] == [CVE]
    assert ("page limit" in str(result.failures)) is (count > 100)


def test_repeated_page_is_a_visible_partial_failure():
    result = fetch(lambda r: httpx.Response(200, json={"value": [advisory()], "@odata.count": 5}))
    assert len(result.items) == 1 and result.status == "partial_failure"
    assert "no progress" in str(result.failures)


def test_transient_connect_timeout_retries_once(monkeypatch):
    pause = AsyncMock()
    monkeypatch.setattr("src.scrapers.security.asyncio.sleep", pause)
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectTimeout("fixture timeout", request=request)
        return httpx.Response(200, json={"value": [advisory()]})
    result = fetch(handler)
    assert len(calls) == 2 and result.status == "success" and len(result.items) == 1
    pause.assert_awaited_once_with(1)


@pytest.mark.parametrize("payload", [{"value": None}, {"wrong": []},
    {"value": [], "@odata.count": "unknown"}, {"value": [], "@odata.count": 1}])
def test_invalid_or_inconsistent_payload_is_not_successful_empty(payload):
    result = fetch(lambda r: httpx.Response(200, json=payload))
    assert result.failures and result.items == [] and result.status == "failure"


def test_malformed_entry_does_not_discard_good_advisories():
    result = fetch(lambda r: httpx.Response(200, json={"value": [
        {"cveNumber": "../invalid"}, advisory(), advisory(releaseDate=None),
    ]}))
    assert result.status == "partial_failure" and len(result.items) == 1
    assert len(result.failures) == 2


def test_error_on_later_page_retains_earlier_items():
    def handler(request):
        if request.url.params["$skip"] == "0":
            return httpx.Response(200, json={"value": [advisory()], "@odata.count": 2})
        return httpx.Response(400)
    result = fetch(handler)
    assert result.status == "partial_failure" and len(result.items) == 1
    assert "MSRC/page:2" in result.failures


def test_msrc_is_opt_in():
    result = fetch(lambda r: pytest.fail("MSRC must not be requested when disabled"), msrc_enabled=False)
    assert result.status == "empty"


def test_exhausted_timeout_is_reported_without_hiding_other_sources(monkeypatch):
    monkeypatch.setattr("src.scrapers.security.asyncio.sleep", AsyncMock())
    calls = []

    def handler(request):
        if request.url.host == "api.github.com":
            return httpx.Response(200, json=[{
                "ghsa_id": "GHSA-test-test-test", "cve_id": CVE,
                "summary": "Fixture", "html_url": "https://github.com/advisories/GHSA-test-test-test",
                "updated_at": "2026-12-06T16:00:00Z", "published_at": "2026-12-06T16:00:00Z",
            }])
        calls.append(request)
        raise httpx.ConnectTimeout("fixture timeout", request=request)
    result = fetch(handler, github_advisories_enabled=True, ecosystems=["pip"])
    assert result.status == "partial_failure" and len(result.items) == 1
    assert len(calls) == 2
