import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from src.models import (
    CategoryGroupConfig, ClassificationResult, ContentAnalysis, ContentItem,
    DigestConfig, ProcessingResult, SourceType,
)
from src.orchestrator import HorizonOrchestrator
from src.ai.summarizer import DailySummarizer
from src.processing.stories import group_digest_stories
from src.services.webhook import _rendered_message_length
from src.services.webhook import _telegram_html_from_markdown


def item(key, title, *, profile="personal-radar", metadata=None, score=8):
    return ContentItem(
        id=key, title=title, url=f"https://example.org/{key}",
        source_type=SourceType.RSS, published_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        profile=profile, metadata=metadata or {},
        processing=ProcessingResult(
            classification=ClassificationResult(profile=profile, method="source_override"),
            analysis=ContentAnalysis(score=score, reason="fixture", summary=title),
        ),
    )


def select(items, limit=30):
    digest = DigestConfig(
        group_by="profile",
        category_groups={
            "platform": CategoryGroupConfig(limit=limit, categories=["personal-radar"]),
            "security": CategoryGroupConfig(limit=limit, categories=["security-radar"]),
        },
    ).model_copy(update={"group_related": True})
    orchestrator = HorizonOrchestrator.__new__(HorizonOrchestrator)
    orchestrator.config = SimpleNamespace(digest=digest)
    return orchestrator.apply_balanced_digest(items, log=False).items


def test_identical_news_from_different_urls_uses_one_digest_slot():
    title = "Интеграция протокола QUIC в ядро Linux 7.5"
    result = select([item("vendor", title), item("telegram", title)])
    assert len(result) == 1
    assert result[0].metadata["digest_members"][1]["url"] == "https://example.org/telegram"


def advisory(number, package="tar", ecosystem="npm", score=8):
    return item(
        str(number), f"CVE-2026-{number}: {package} vulnerability",
        profile="security-radar", score=score,
        metadata={"cve_ids": [f"CVE-2026-{number}"],
                  "security_packages": [{"ecosystem": ecosystem, "name": package}]},
    ).model_copy(update={"source_type": SourceType.SECURITY})


def github_release(version, *, prerelease=False):
    result = item(version, f"argoproj/argo-cd released {version}", metadata={
        "repo": "argoproj/argo-cd", "tag": version, "prerelease": prerelease,
    })
    result.source_type = SourceType.GITHUB
    return result


def test_opennet_short_link_and_query_link_identify_same_article():
    a = item("a", "QUIC support lands", score=7)
    b = item("b", "Linux networking announcement", score=6)
    a.url = "https://www.opennet.ru/opennews/art.shtml?num=66807"
    b.url = "https://opennet.ru/66807/"
    result = select([a, b])
    assert len(result) == 1
    assert len(result[0].metadata["digest_members"]) == 2
    b.url = "https://opennet.ru/66808/"
    assert len(select([a, b])) == 2


def test_same_event_in_different_profiles_remains_independently_scored():
    a = item("a", "Integration of QUIC into Linux kernel 7.5")
    b = item("b", a.title, profile="work-radar", score=9)
    assert len(group_digest_stories([a, b])) == 2


def test_generic_equal_headlines_do_not_merge_unrelated_projects():
    title = "A new release with important bug fixes"
    assert len(select([item("project-a", title), item("project-b", title)])) == 2


def test_release_series_preserves_each_version_and_prerelease_stays_separate():
    versions = ["v3.6.4", "v3.5.10", "v3.4.16"]
    result = select([github_release(v) for v in versions] + [github_release("v4.0.0-rc1", prerelease=True)])
    assert len(result) == 2
    group = next(row for row in result if row.metadata.get("digest_group"))
    assert {m["version"] for m in group.metadata["digest_members"]} == set(versions)


def test_package_series_occupies_one_slot_and_other_topic_fills_freed_slot():
    series = [advisory(number, score=9) for number in range(140234, 140251)]
    another = advisory(58250, "nats-server", "go", score=8)
    before = [row.model_dump(mode="json") for row in series]
    result = select(series + [another], limit=2)
    assert len(result) == 2
    bundle = next(row for row in result if row.metadata.get("digest_group"))
    assert len(bundle.metadata["digest_members"]) == 17
    assert result[1].id == another.id
    assert [row.model_dump(mode="json") for row in series] == before


def test_bundles_are_bounded_idempotent_and_keep_all_advisories():
    rows = [advisory(number) for number in range(140234, 140275)]
    first = group_digest_stories(rows)
    assert len(first) == 3
    assert sum(len(row.metadata.get("digest_members", [row])) for row in first) == 41
    second = group_digest_stories(first)
    assert [r.model_dump(mode="json") for r in second] == [r.model_dump(mode="json") for r in first]


def test_package_names_are_scoped_by_ecosystem_and_day():
    a, b = advisory(140234), advisory(140235, ecosystem="pip")
    c = advisory(140236)
    c.published_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert len(select([a, b, c])) == 3


def test_equal_scores_keep_original_family_order():
    rows = [github_release("v3.6.4"), item("another", "Unrelated news"), github_release("v3.5.10")]
    result = select(rows)
    assert result[0].id == "v3.6.4"
    assert result[1].id == "another"


def test_grouping_is_opt_in_for_other_configurations():
    orchestrator = HorizonOrchestrator.__new__(HorizonOrchestrator)
    orchestrator.config = SimpleNamespace(digest=DigestConfig())
    rows = [item("a", "Integration of QUIC into Linux kernel 7.5"),
            item("b", "Integration of QUIC into Linux kernel 7.5")]
    assert orchestrator.apply_balanced_digest(rows, log=False).items == rows


def test_invalid_or_multiple_package_identities_are_not_bundled():
    a, b = advisory(140234), advisory(140235)
    a.metadata["security_packages"].append({"ecosystem": "npm", "name": "other"})
    assert len(select([a, b])) == 2
    a.metadata["security_packages"] = [{"ecosystem": "npm", "name": ["invalid"]}]
    assert len(select([a, b])) == 2


def test_bundle_renders_every_cve_link_and_stays_within_telegram_limit():
    source = [advisory(n) for n in range(140234, 140254)]
    grouped = select(source)
    summarizer = DailySummarizer()
    view = summarizer.build_view(grouped, "ru")
    message = summarizer.generate_webhook_profile_overview(
        view.groups[0], view.groups[0].items, "2026-12-02", 280, language="ru",
    )
    markdown = asyncio.run(summarizer.generate_summary(grouped, "2026-12-02", 280, language="ru"))
    assert len(view.groups[0].items) == 1
    assert "tar (npm)" in _telegram_html_from_markdown(message)
    assert "Тем в подборке: 1." in message
    for row in source:
        assert row.id in message
        assert str(row.url) in message
        assert str(row.url) in markdown
    assert _rendered_message_length(message, "telegram") <= 3500
