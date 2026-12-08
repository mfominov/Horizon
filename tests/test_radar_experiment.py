import json
from datetime import datetime, timezone
from pathlib import Path

from src.models import Config, ContentItem, SourceType, ClassificationResult, ContentAnalysis, ProcessingResult
from src.orchestrator import HorizonOrchestrator
from src.processing import ProfileRegistry
from src.storage.manager import _expand_env_vars


ROOT = Path(__file__).resolve().parents[1]


def test_radar_notifications_drop_scores_below_six_and_cap_main_groups_at_twenty(monkeypatch):
    config = load_radar_config(monkeypatch)
    orchestrator = object.__new__(HorizonOrchestrator)
    orchestrator.config = config
    for profile in ("work-radar", "personal-radar", "security-radar"):
        assert config.processing.profile_settings[profile].threshold == 6
        rows = [ContentItem(
            id=f"{profile}:{score}", source_type=SourceType.RSS,
            title="Fixture", url="https://example.com/fixture",
            published_at=datetime.now(timezone.utc), profile=profile,
            processing=ProcessingResult(
                classification=ClassificationResult(profile=profile, method="source_override"),
                analysis=ContentAnalysis(score=score, reason="Fixture", summary="Fixture"),
            ),
        ) for score in (0, 3, 5.9, 6, 8)]
        assert [x.processing.analysis.score for x in rows if orchestrator.passes_profile_filter(x)] == [6, 8]
    assert {key: value.limit for key, value in config.digest.category_groups.items()
            if key != "poc"} == {"work": 20, "personal": 20, "security": 20}


def test_each_radar_has_independent_twenty_item_quota_and_poc_has_five(monkeypatch):
    config = load_radar_config(monkeypatch)
    orchestrator = object.__new__(HorizonOrchestrator)
    orchestrator.config = config
    items = []
    for index, profile in enumerate(config.digest.profile_order):
        for ordinal in range(35):
            items.append(ContentItem(
                id=f"{profile}:{ordinal}", source_type=SourceType.RSS,
                title=f"Example {ordinal}", url=f"https://example.com/{profile}/{ordinal}", published_at=datetime.now(timezone.utc),
                profile=profile, processing=ProcessingResult(
                    classification=ClassificationResult(profile=profile, method="source_override"),
                    analysis=ContentAnalysis(score=9-index, reason="Evidence", summary="Summary"),
                ),
            ))
    result = orchestrator.apply_balanced_digest(items, log=False)
    assert len(result.items) == 65
    for profile in config.digest.profile_order:
        assert sum(item.profile == profile for item in result.items) == (5 if profile == "security-poc" else 20)


def test_pipeline_does_not_fill_empty_places_with_weak_items(monkeypatch):
    import asyncio

    config = load_radar_config(monkeypatch)
    orchestrator = object.__new__(HorizonOrchestrator)
    orchestrator.config = config
    rows = []
    for profile in config.digest.profile_order:
        for number, score in enumerate([8, 6, 5.9, 3, 0]):
            rows.append(ContentItem(
                id=f"{profile}:{number}", source_type=SourceType.RSS,
                title=f"Fixture {number}", url=f"https://example.com/{profile}/{number}",
                published_at=datetime.now(timezone.utc), profile=profile,
                processing=ProcessingResult(
                    classification=ClassificationResult(profile=profile, method="source_override"),
                    analysis=ContentAnalysis(score=score, reason="Fixture", summary="Fixture"),
                ),
            ))
    selected = asyncio.run(orchestrator.filter_items(rows, topic_dedup=False, log=False))
    assert len(selected.items) == 8
    assert all(x.processing.analysis.score >= 6 for x in selected.items)
    assert all(sum(x.profile == profile for x in selected.items) == 2
               for profile in config.digest.profile_order)


def load_radar_config(monkeypatch) -> Config:
    monkeypatch.setenv("OPENROUTER_MODEL", "openai/gpt-4.1-mini")
    monkeypatch.setenv("HORIZON_WEBHOOK_URL", "https://example.com/horizon-dry-run")
    raw = json.loads((ROOT / "data/config.radars.example.json").read_text())
    return Config.model_validate(_expand_env_vars(raw))


def test_radar_config_uses_openrouter_and_four_explicit_profiles(monkeypatch):
    config = load_radar_config(monkeypatch)
    registry = ProfileRegistry.load(ROOT / "profiles", config.processing.default_profile)

    assert config.ai.provider == "openai"
    assert config.ai.base_url == "https://openrouter.ai/api/v1"
    assert config.ai.api_key_env == "OPENROUTER_API_KEY"
    assert config.digest.group_by == "profile"
    assert config.digest.profile_order == [
        "work-radar",
        "personal-radar",
        "security-radar",
        "security-poc",
    ]
    assert registry.get("work-radar").analysis_prompt
    assert registry.get("personal-radar").analysis_prompt
    assert registry.get("security-radar").analysis_prompt
    assert registry.get("security-poc").analysis_prompt
    assert config.sources.security.poc.enabled
    assert config.sources.security.poc.discovery_enabled
    registry.validate_source_references(config.sources.model_dump(mode="json"))


def test_experiment_routes_ai_platform_and_security_sources(monkeypatch):
    config = load_radar_config(monkeypatch)
    all_profiles = {"work-radar", "personal-radar", "security-radar"}

    def routes(route):
        return set(route) if isinstance(route, list) else {route}

    releases = [s for s in config.sources.github if s.type == "repo_releases"]
    assert all(s.profile == "personal-radar" for s in releases)
    assert {("backstage", "backstage"), ("argoproj", "argo-cd"),
            ("crossplane", "crossplane"), ("cilium", "cilium"),
            ("open-telemetry", "opentelemetry-collector")} <= {
                (s.owner, s.repo) for s in releases
            }
    discovery = next(s for s in config.sources.github if s.type == "personalized_discovery")
    assert discovery.fan_out_profiles
    assert routes(discovery.profile) == all_profiles
    assert discovery.seed_sources == ["watched", "starred"]
    assert discovery.max_search_queries <= 10

    feeds = {s.name: s for s in config.sources.rss}
    assert len(feeds) == len(config.sources.rss)
    assert routes(feeds["OpenNET"].profile) == {"personal-radar", "security-radar"}
    assert feeds["Kubernetes Blog"].profile == "personal-radar"
    assert feeds["selfh.st"].profile == "personal-radar"
    for name in ("TechCrunch", "The Verge", "GitHub Changelog", "Cloudflare Blog"):
        assert routes(feeds[name].profile) == all_profiles
        assert feeds[name].enabled
    for name in ("OpenAI News", "Google DeepMind"):
        assert feeds[name].profile == "work-radar"
        assert feeds[name].enabled
    assert feeds["Backstage Blog"].profile == "personal-radar"
    for name in ("Debian Security Advisories", "Kubernetes Official CVE Feed",
                 "Ubuntu Security Notices", "CISA Cybersecurity Advisories",
                 "PortSwigger Research",
                 "Trail of Bits", "BleepingComputer", "Krebs on Security"):
        assert feeds[name].profile == "security-radar"
        assert feeds[name].enabled
    assert not feeds["Microsoft Security Response Center"].enabled
    assert config.sources.security.msrc_enabled
    for name in ("WIRED", "Ars Technica", "Martin Fowler", "AWS Architecture",
                 "AWS Cloud Operations", "AWS Security", "AWS What's New",
                 "The Hacker News"):
        assert not feeds[name].enabled

    for source in (config.sources.hackernews, config.sources.ossinsight,
                   config.sources.google_news, config.sources.linkedin):
        assert routes(source.profile) == all_profiles
    channels = config.sources.telegram.channels
    handles = [s.channel.casefold() for s in channels]
    assert len(handles) == len(set(handles)) == 56
    assert {"devops_fm", "poxek", "pwnai", "deckhouse_news", "github"} <= set(handles)
    assert all(s.enabled and 1 <= s.fetch_limit <= 10 for s in channels)
    assert all(routes(s.profile) == all_profiles for s in config.sources.telegram.channels)
    assert not config.sources.telegram_user.enabled


def test_current_profiles_render_four_source_linked_notifications(monkeypatch):
    from src.ai.summarizer import DailySummarizer
    from src.services.webhook import WebhookNotifier, _rendered_message_length

    config = load_radar_config(monkeypatch)
    registry = ProfileRegistry.load(ROOT / "profiles", config.processing.default_profile)
    config.webhook.platform = "telegram"
    config.webhook.delivery = "profile_overviews"
    config.webhook.profile_message_char_limit = 3500
    summarizer = DailySummarizer(registry.names, config.digest.profile_order)
    items = [
        ContentItem(
            id=f"{profile}:{number}", source_type=SourceType.RSS,
            title=f"Материал {number}: " + "Практическое применение " * 10,
            url=f"https://example.com/{profile}/{number}",
            published_at=datetime.now(timezone.utc), profile=profile,
            processing=ProcessingResult(
                classification=ClassificationResult(profile=profile, method="source_override"),
                analysis=ContentAnalysis(score=8, reason="Evidence", summary="Summary"),
            ),
        )
        for profile in config.digest.profile_order
        for number in range(5 if profile == "security-poc" else 20)
    ]
    messages = WebhookNotifier(config.webhook).build_daily_summary_messages(
        summary="", important_items=items, all_items_count=65,
        date="2026-11-30", lang="ru", summarizer=summarizer,
    )
    expected_names = {
        "work-radar": "Work Radar — AIOps и трансформация",
        "personal-radar": "Platform Radar",
        "security-radar": "Security Radar",
        "security-poc": "CVE PoC — на проверку",
    }
    for profile, name in expected_names.items():
        pages = [m for m in messages if m["item_profile"] == profile]
        assert len(pages) >= 1 if profile == "security-poc" else len(pages) > 1
        assert all(name in m["message_title"] for m in pages)
        joined = "\n".join(m["summary"] for m in pages)
        for number in range(5 if profile == "security-poc" else 20):
            assert joined.count(f"(https://example.com/{profile}/{number})") == 1
    assert all(_rendered_message_length(m["summary"], "telegram") <= 3500 for m in messages)
    assert "Personal Radar" not in "\n".join(m["summary"] for m in messages)


def test_cross_source_dedup_keeps_same_url_for_independent_radars():
    base = {
        "source_type": SourceType.RSS,
        "title": "Example",
        "url": "https://example.com/project",
        "content": "Example project",
        "published_at": datetime(2026, 11, 17, tzinfo=timezone.utc),
    }
    items = [
        ContentItem(id="work", profile="work-radar", **base),
        ContentItem(id="personal", profile="personal-radar", **base),
        ContentItem(id="security", profile="security-radar", **base),
    ]
    orchestrator = object.__new__(HorizonOrchestrator)

    result = orchestrator.merge_cross_source_duplicates(items)

    assert [item.profile for item in result] == [
        "work-radar",
        "personal-radar",
        "security-radar",
    ]
