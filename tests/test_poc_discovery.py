import asyncio
from datetime import datetime, timezone
from io import StringIO

import httpx
import pytest
from rich.console import Console

from src.models import (
    ClassificationResult, ContentAnalysis, ContentArtifact, ProcessingResult,
    SecurityPoCConfig, SecuritySourceConfig, SourcesConfig,
)
from src.ai.summarizer import DailySummarizer
from src.orchestrator import HorizonOrchestrator
from src.scrapers.base import FetchResult
from src.scrapers.security import SecurityScraper
from src.scrapers.security_poc_discovery import SecurityPoCDiscoveryScraper
from src.services.webhook import WebhookNotifier
from test_radar_experiment import load_radar_config

SINCE = datetime(2026, 12, 7, 5, 30, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 8, 5, 30, tzinfo=timezone.utc)


def repository(name="researcher/CVE-2024-4577-PoC", **overrides):
    return {"full_name": name, "created_at": "2026-12-07T08:00:00Z",
            "pushed_at": "2026-12-08T01:00:00Z", "size": 1,
            "description": "Unverified PoC metadata fixture for a service vulnerability",
            "fork": False, "archived": False, "private": False, **overrides}


def payload(rows, **overrides):
    return {"items": rows, "total_count": len(rows), "incomplete_results": False, **overrides}


def fetch(handler, **overrides):
    async def run():
        cfg = SecurityPoCConfig(**({"enabled": True, "discovery_enabled": True} | overrides))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            scraper = SecurityPoCDiscoveryScraper(cfg, client)
            scraper._now = lambda: NOW
            return await scraper.fetch(SINCE)
    return asyncio.run(run())


def test_new_repository_for_old_cve_is_found_without_news_or_catalog(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "fixture-only-token")
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.host == "api.github.com"
        assert request.url.path == "/search/repositories"
        assert "created:>=2026-12-07" in request.url.params["q"]
        assert "pushed:" not in request.url.params["q"]
        assert request.headers["Authorization"] == "Bearer fixture-only-token"
        return httpx.Response(200, json=payload([repository()]))

    result = fetch(handler)
    assert result.status == "success" and len(result.items) == len(requests) == 1
    item = result.items[0]
    assert item.metadata["cve_ids"] == ["CVE-2024-4577"]
    assert item.profile == "security-poc" and item.metadata["poc"]["status"] == "unverified"
    assert item.metadata["poc"]["poc_published_at"] is None
    assert item.metadata["poc"]["repository_created_at"].startswith("2026-12-07")
    assert "README were NOT fetched" in item.content
    assert str(item.url) == "https://github.com/researcher/CVE-2024-4577-PoC"


@pytest.mark.parametrize("overrides", [
    {"created_at": "2026-12-07T05:29:59Z"},
    {"created_at": "2026-12-09T01:00:00Z"},
    {"fork": True}, {"private": True}, {"archived": True}, {"disabled": True},
    {"size": 0}, {"pushed_at": None},
    {"full_name": "researcher/general-poc-list"},
    {"full_name": "researcher/CVE-2024-4577-CVE-2024-9999"},
    {"full_name": "researcher/CVE-2024-4577", "description": "Version history only"},
])
def test_old_recently_pushed_and_unrelated_repositories_are_excluded(overrides):
    result = fetch(lambda r: httpx.Response(200, json=payload([repository(**overrides)])))
    assert result.items == [] and result.status == "empty"


def test_url_is_built_from_validated_identity_not_untrusted_html_url():
    result = fetch(lambda r: httpx.Response(200, json=payload([
        repository(html_url="https://internal.invalid/secret"),
        repository(full_name="../CVE-2024-9999-PoC"),
    ])))
    assert result.status == "partial_failure" and len(result.items) == 1
    assert str(result.items[0].url).startswith("https://github.com/researcher/")


def test_empty_or_malformed_search_is_visible_and_good_rows_survive():
    result = fetch(lambda r: httpx.Response(200, json=payload([
        repository(created_at=None), repository()
    ], incomplete_results=True)))
    assert len(result.items) == 1 and len(result.failures) == 2
    assert result.status == "partial_failure"


@pytest.mark.parametrize("data", [{}, {"items": None, "total_count": 1},
                                  {"items": [], "total_count": "1"},
                                  {"items": [], "total_count": 1, "incomplete_results": False}])
def test_invalid_search_payload_fails(data):
    assert fetch(lambda r: httpx.Response(200, json=data)).status == "failure"


def test_pagination_never_follows_upstream_link_and_preserves_partial_results():
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.host == "api.github.com"
        if request.url.params["page"] == "1":
            return httpx.Response(200, json=payload([repository()], total_count=101),
                                  headers={"Link": '<https://untrusted.invalid/>; rel="next"'})
        return httpx.Response(403)
    result = fetch(handler)
    assert len(result.items) == 1 and result.status == "partial_failure"
    assert len(requests) == 2


def test_pagination_limit_and_repeated_pages_are_reported():
    handler = lambda r: httpx.Response(200, json=payload([repository()], total_count=201))
    capped = fetch(handler, discovery_max_pages=1)
    assert len(capped.items) == 1 and "truncated" in str(capped.failures)
    repeated = fetch(handler)
    assert len(repeated.items) == 1 and "no progress" in str(repeated.failures)


def test_one_cve_and_two_repositories_per_owner_diversify_bounded_queue():
    rows = [repository(f"bulk/CVE-2025-{10000+n}-PoC") for n in range(5)]
    rows += [repository("other/CVE-2025-10004-PoC")]
    rows += [repository(f"owner{n}/CVE-2024-{20000+n}-PoC") for n in range(5)]
    result = fetch(lambda r: httpx.Response(200, json=payload(rows)), discovery_max_repositories=5)
    assert len(result.items) == 5
    assert sum(x.author == "bulk" for x in result.items) <= 2
    assert len({x.metadata["cve_ids"][0] for x in result.items}) == 5


def test_discovery_is_opt_in_and_does_not_follow_redirects():
    result = fetch(lambda r: pytest.fail("No network when disabled"), discovery_enabled=False)
    assert result.status == "empty"
    calls = []

    def redirect(request):
        calls.append(request)
        return httpx.Response(302, headers={"Location": "https://untrusted.invalid/"})
    assert fetch(redirect).status == "failure" and len(calls) == 1
    assert fetch(lambda r: pytest.fail("Master switch must disable discovery"), enabled=False).status == "empty"


def test_new_source_keeps_shared_five_item_quota_and_unverified_telegram_links(monkeypatch):
    config = load_radar_config(monkeypatch)
    rows = [repository(f"owner{n}/CVE-2024-{10000+n}-PoC") for n in range(8)]
    items = fetch(lambda r: httpx.Response(200, json=payload(rows))).items
    for item in items:
        item.processing = ProcessingResult(
            classification=ClassificationResult(profile="security-poc", method="source_override"),
            analysis=ContentAnalysis(score=7, reason="Fixture", summary="Fixture"),
            artifacts={"ru": ContentArtifact(language="ru", title="Проверенный эксплойт", blocks=[])},
        )
    orchestrator = object.__new__(HorizonOrchestrator)
    orchestrator.config = config
    selected = orchestrator.apply_balanced_digest(items, log=False).items
    assert len(selected) == 5
    config.webhook.delivery = "profile_overviews"
    config.webhook.platform = "telegram"
    messages = WebhookNotifier(config.webhook).build_daily_summary_messages(
        summary="", important_items=selected, all_items_count=8, date="2026-12-08",
        lang="ru", summarizer=DailySummarizer({"security-poc": {"ru": "CVE PoC — на проверку"}}),
    )
    text = "\n".join(x["summary"] for x in messages)
    assert "PoC не проверен" in text and "Проверенный эксплойт" not in text
    assert all(str(item.url) in text and item.metadata["cve_ids"][0] in text for item in selected)


def test_independent_poc_source_runs_when_news_collection_is_empty(monkeypatch):
    config = load_radar_config(monkeypatch)
    config.sources = SourcesConfig(security=SecuritySourceConfig(
        enabled=True, poc=SecurityPoCConfig(enabled=True, discovery_enabled=True)
    ), hackernews={"enabled": False}, reddit={"enabled": False},
        telegram={"enabled": False}, ossinsight={"enabled": False})
    orchestrator = object.__new__(HorizonOrchestrator)
    orchestrator.config = config
    orchestrator.console = Console(file=StringIO())
    orchestrator.icons = {"fetch": "", "detail": ""}

    async def empty(self, since):
        self.kev = {"CVE-2024-4577": {"cveID": "CVE-2024-4577"}}
        return FetchResult(successful=1)

    class Discovery:
        def __init__(self, *args, **kwargs):
            pass

        async def fetch(self, since):
            item = SecurityPoCDiscoveryScraper(
                SecurityPoCConfig(), None
            )._item(repository(), SINCE, NOW)
            return FetchResult(items=[item], successful=1)

    monkeypatch.setattr(SecurityScraper, "fetch", empty)
    monkeypatch.setattr("src.orchestrator.SecurityPoCDiscoveryScraper", Discovery, raising=False)
    items = asyncio.run(orchestrator.fetch_all_sources(SINCE))
    assert "New GitHub PoC" in [x.source_name for x in orchestrator.last_fetch_report.outcomes]
    assert items[0].metadata["kev"][0]["cveID"] == "CVE-2024-4577"
    assert "CISA KEV confirms" in items[0].content
