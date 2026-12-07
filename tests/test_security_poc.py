import asyncio
from datetime import datetime, timedelta, timezone
from io import StringIO
from types import SimpleNamespace

import httpx
import pytest
from rich.console import Console

from src.ai.summarizer import DailySummarizer
from src.models import (
    ClassificationResult, ContentAnalysis, ContentArtifact, ContentItem,
    ProcessingResult, SecurityPoCConfig, SecuritySourceConfig, SourcesConfig, SourceType,
)
from src.orchestrator import HorizonOrchestrator
from src.scrapers.base import FetchResult
from src.scrapers.security import SecurityScraper
from src.scrapers.security_poc import MAX_CATALOG_BYTES, SecurityPoCScraper, catalog_links
from src.services.webhook import WebhookNotifier, _rendered_message_length
from test_radar_experiment import load_radar_config

SINCE = datetime(2026, 12, 7, tzinfo=timezone.utc)
CVE = "CVE-2026-12345"


def context(cve=CVE, **overrides):
    values = dict(id=f"context:{cve}", title=f"{cve}: Example service flaw",
                  url=f"https://vendor.example/advisory/{cve}",
                  source_type=SourceType.SECURITY, published_at=SINCE,
                  profile="security-radar", content="Apply the vendor update.",
                  metadata={"cve_ids": [cve]})
    return ContentItem(**(values | overrides))


def catalog(cve=CVE, suffix=""):
    return f"""### [{cve}](https://example.com/{cve})
### Description
Fixture metadata only. No executable code.
### POC
#### Reference
- https://github.com/researcher/{cve}{suffix}
- https://github.com/vendor/service/security/advisories/GHSA-test-test-test
#### Github
- https://github.com/other/{cve}
"""


def fetch(candidates, handler, **settings):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await SecurityPoCScraper(
                SecurityPoCConfig(enabled=True, **settings), client, candidates
            ).fetch(SINCE)
    return asyncio.run(run())


def test_catalog_is_cve_specific_and_ignores_general_lists_and_unsafe_links():
    text = catalog() + f"""
- https://github.com/researcher/general-list
- https://github.com/researcher/{CVE}0
- https://github.com/researcher/{CVE}?access_token=not-a-secret
- https://github.com.evil.example/researcher/{CVE}
- https://user@github.com/researcher/{CVE}
- http://github.com/researcher/{CVE}
- https://github.com/researcher/{CVE}/blob/main/execute.py
- javascript:alert(1)
- https://[malformed-url
- https://github.com/../{CVE}
### Other
- https://github.com/not-poc/{CVE}
"""
    assert catalog_links(text, CVE) == [
        f"https://github.com/researcher/{CVE}", f"https://github.com/other/{CVE}"
    ]
    with pytest.raises(ValueError, match="heading mismatch"):
        catalog_links(catalog("CVE-2026-54321"), CVE)
    with pytest.raises(ValueError, match="format"):
        catalog_links(f"### [{CVE}](https://example.com)", CVE)


@pytest.mark.parametrize("name", [f"PoC_{CVE}", f"{CVE}_PoC", f"{CVE}-PoC"])
def test_repository_name_separators_preserve_exact_cve_match(name):
    text = catalog().replace(f"researcher/{CVE}", f"researcher/{name}")
    assert catalog_links(text, CVE)[0] == f"https://github.com/researcher/{name}"


def test_only_current_unique_cves_are_queried_and_no_code_or_credentials_are_requested(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "fixture-token-never-sent")
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.host == "raw.githubusercontent.com"
        assert request.url.path == f"/trickest/cve/main/2026/{CVE}.md"
        assert "Authorization" not in request.headers
        return httpx.Response(200, text=catalog())

    result = fetch([context(), context(id="duplicate"),
                    context("CVE-2025-99999", published_at=SINCE-timedelta(days=1)),
                    context("not-a-CVE", title="A general security story", metadata={})], handler)
    assert result.status == "success" and len(requests) == 1
    item = result.items[0]
    assert item.profile == "security-poc" and str(item.url).endswith(CVE)
    assert item.metadata["poc"]["status"] == "unverified"
    assert item.metadata["poc"]["poc_published_at"] is None
    assert item.metadata["poc"]["advisory_url"] == str(context().url)
    assert "NOT been fetched, executed, or verified" in item.content


def test_lookup_bound_prefers_kev_and_keeps_stable_result_order():
    requests = []

    def handler(request):
        cve = request.url.path.rsplit("/", 1)[-1][:-3]
        requests.append(cve)
        return httpx.Response(200, text=catalog(cve))

    result = fetch([context("CVE-2026-11111"),
                    context("CVE-2026-22222", metadata={"kev": [{"cveID": "CVE-2026-22222"}]}),
                    context("CVE-2026-33333")], handler, max_cves=2)
    assert requests == ["CVE-2026-22222", "CVE-2026-11111"]
    assert [x.metadata["cve_ids"][0] for x in result.items] == requests


def test_missing_or_unrelated_catalog_entry_creates_no_filler():
    assert fetch([context()], lambda r: httpx.Response(404)).status == "empty"
    result = fetch([context()], lambda r: httpx.Response(200, text=catalog().replace(
        f"https://github.com/researcher/{CVE}", "https://github.com/researcher/general"
    ).replace(f"https://github.com/other/{CVE}", "https://github.com/other/general")))
    assert result.items == [] and result.status == "empty"


@pytest.mark.parametrize("response", [
    httpx.Response(302, headers={"Location": "https://untrusted.example/code"}),
    httpx.Response(503),
    httpx.Response(200, text="X" * (MAX_CATALOG_BYTES + 1)),
    httpx.Response(200, text=catalog("CVE-2026-99999")),
])
def test_bad_entry_does_not_discard_successful_other_cves(response):
    count = 0

    def handler(request):
        nonlocal count
        count += 1
        if CVE in request.url.path:
            return response
        return httpx.Response(200, text=catalog("CVE-2026-54321"))

    result = fetch([context(), context("CVE-2026-54321")], handler)
    assert result.status == "partial_failure" and CVE in result.failures
    assert len(result.items) == 1 and count == 2


def test_poc_render_keeps_cve_status_and_provenance_even_when_model_title_is_wrong(monkeypatch):
    config = load_radar_config(monkeypatch)
    result = fetch([context()], lambda r: httpx.Response(200, text=catalog()))
    item = result.items[0]
    item.processing = ProcessingResult(
        classification=ClassificationResult(profile="security-poc", method="source_override"),
        analysis=ContentAnalysis(score=7, reason="Fixture", summary="Fixture"),
        artifacts={"ru": ContentArtifact(language="ru", title="Работоспособность подтверждена", blocks=[])},
    )
    summarizer = DailySummarizer({"security-poc": {"ru": "CVE PoC — на проверку"}})
    config.webhook.platform = "telegram"
    config.webhook.delivery = "profile_overviews"
    messages = WebhookNotifier(config.webhook).build_daily_summary_messages(
        summary="", important_items=[item], all_items_count=100, date="2026-12-07",
        lang="ru", summarizer=summarizer,
    )
    text = messages[0]["summary"]
    assert CVE in text and "PoC не проверен" in text
    assert "Работоспособность подтверждена" not in text
    assert str(item.url) in text and "vendor.example/advisory" in text and "trickest/cve/blob" in text
    assert _rendered_message_length(text, "telegram") <= 3500


@pytest.mark.parametrize("failure", [False, True])
def test_orchestrator_adds_poc_outcome_without_hiding_main_source_failure(monkeypatch, failure):
    config = load_radar_config(monkeypatch)
    config.sources = SourcesConfig(security=SecuritySourceConfig(
        enabled=True, poc=SecurityPoCConfig(enabled=True)
    ), hackernews={"enabled": False}, reddit={"enabled": False},
        telegram={"enabled": False}, ossinsight={"enabled": False})
    orchestrator = object.__new__(HorizonOrchestrator)
    orchestrator.config = config
    orchestrator.console = Console(file=StringIO())
    orchestrator.icons = {"fetch": "", "detail": ""}

    async def primary(self, since):
        if failure:
            return FetchResult(failures={"advisories": "unavailable"})
        return FetchResult(items=[context()], successful=1)

    async def poc(self, since):
        assert self.candidates[0].id == context().id
        return FetchResult(items=[context(id="poc", profile="security-poc")], successful=1)

    monkeypatch.setattr(SecurityScraper, "fetch", primary)
    monkeypatch.setattr(SecurityPoCScraper, "fetch", poc)
    items = asyncio.run(orchestrator.fetch_all_sources(SINCE))
    assert orchestrator.last_fetch_report.all_failed is failure
    assert len(items) == (0 if failure else 2)
    assert len(orchestrator.last_fetch_report.outcomes) == (1 if failure else 2)
