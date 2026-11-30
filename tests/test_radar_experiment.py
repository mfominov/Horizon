import json
from datetime import datetime, timezone
from pathlib import Path

from src.models import Config, ContentItem, SourceType, ClassificationResult, ContentAnalysis, ProcessingResult
from src.orchestrator import HorizonOrchestrator
from src.processing import ProfileRegistry
from src.storage.manager import _expand_env_vars


ROOT = Path(__file__).resolve().parents[1]


def test_each_radar_retains_30_items_despite_other_profile_scores(monkeypatch):
    config = load_radar_config(monkeypatch)
    orchestrator = object.__new__(HorizonOrchestrator)
    orchestrator.config = config
    items = []
    for index, profile in enumerate(config.digest.profile_order):
        for ordinal in range(35):
            items.append(ContentItem(
                id=f"{profile}:{ordinal}", source_type=SourceType.RSS,
                title="Example", url="https://example.com", published_at=datetime.now(timezone.utc),
                profile=profile, processing=ProcessingResult(
                    classification=ClassificationResult(profile=profile, method="source_override"),
                    analysis=ContentAnalysis(score=9-index, reason="Evidence", summary="Summary"),
                ),
            ))
    result = orchestrator.apply_balanced_digest(items, log=False)
    assert len(result.items) == 90
    for profile in config.digest.profile_order:
        assert sum(item.profile == profile for item in result.items) == 30


def load_radar_config(monkeypatch) -> Config:
    monkeypatch.setenv("OPENROUTER_MODEL", "openai/gpt-4.1-mini")
    monkeypatch.setenv("HORIZON_WEBHOOK_URL", "https://example.com/horizon-dry-run")
    raw = json.loads((ROOT / "data/config.radars.example.json").read_text())
    return Config.model_validate(_expand_env_vars(raw))


def test_radar_config_uses_openrouter_and_three_explicit_profiles(monkeypatch):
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
    ]
    assert registry.get("work-radar").analysis_prompt
    assert registry.get("personal-radar").analysis_prompt
    assert registry.get("security-radar").analysis_prompt
    registry.validate_source_references(config.sources.model_dump(mode="json"))


def test_experiment_routes_shared_and_security_sources(monkeypatch):
    config = load_radar_config(monkeypatch)

    shared_profiles = {"work-radar", "personal-radar"}
    all_profiles = {"work-radar", "personal-radar", "security-radar"}
    security_feed_urls = {
        "https://www.cisa.gov/cybersecurity-advisories/all.xml",
        "https://ubuntu.com/security/notices/rss.xml",
        "https://github.blog/security/feed/",
        "https://googleprojectzero.blogspot.com/feeds/posts/default",
        "https://www.debian.org/security/dsa-long",
        "https://kubernetes.io/docs/reference/issues-security/official-cve-feed/feed.xml",
        "https://habr.com/ru/rss/hubs/infosecurity/articles/?fl=ru",
        "https://www.opennet.ru/opennews/opennews_6.rss",
    }

    def route_profiles(route):
        return set(route) if isinstance(route, list) else {route}

    github_routes: dict[tuple[str, str], set[str]] = {}
    github_discovery = None
    for source in config.sources.github:
        if source.type == "personalized_discovery":
            github_discovery = source
        else:
            github_routes.setdefault((source.owner, source.repo), set()).add(
                source.profile
            )

    rss_routes: dict[str, set[str]] = {}
    for source in config.sources.rss:
        rss_routes.setdefault(str(source.url), set()).update(
            route_profiles(source.profile)
        )

    telegram_routes: dict[str, set[str]] = {}
    for source in config.sources.telegram.channels:
        telegram_routes.setdefault(source.channel, set()).update(
            route_profiles(source.profile)
        )

    reddit_routes = {
        source.subreddit: route_profiles(source.profile)
        for source in config.sources.reddit.subreddits
    }

    assert set(github_routes) == {
        ("deckhouse", "deckhouse"),
        ("kubernetes", "kubernetes"),
        ("netbirdio", "netbird"),
        ("wg-easy", "wg-easy"),
    }
    assert set(rss_routes) == {
        "https://kubernetes.io/feed.xml",
        "https://selfh.st/rss/",
        "https://www.cncf.io/feed/",
        "https://grafana.com/blog/index.xml",
        "https://blog.cloudflare.com/rss/",
    } | security_feed_urls
    assert set(telegram_routes) == {"devops_fm"}
    assert set(reddit_routes) == {"devops", "selfhosted"}
    assert all(route == shared_profiles for route in github_routes.values())
    assert all(
        route == shared_profiles
        for url, route in rss_routes.items()
        if url not in security_feed_urls
    )
    assert all(rss_routes[url] == {"security-radar"} for url in security_feed_urls)
    assert all(route == shared_profiles for route in telegram_routes.values())
    assert all(route == shared_profiles for route in reddit_routes.values())
    assert github_discovery is not None
    assert route_profiles(github_discovery.profile) == all_profiles
    assert github_discovery.seed_sources == ["watched", "starred"]
    assert github_discovery.max_search_queries <= 10
    assert github_discovery.fan_out_profiles is True
    assert route_profiles(config.sources.hackernews.profile) == shared_profiles
    assert route_profiles(config.sources.ossinsight.profile) == shared_profiles
    assert route_profiles(config.sources.google_news.profile) == shared_profiles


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
