"""Conservative, profile-scoped story identities and daily digest bundles."""

import json
import re
import unicodedata
from collections import defaultdict
from datetime import timezone
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit
from ..models import ContentItem

from .content import COMMENTS_MARKER, split_content

IDENTIFIER = re.compile(r"\b(?:CVE-\d{4}-\d{4,}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})\b", re.I)
MAX_BUNDLE_MEMBERS = 20


def profile_id(item: ContentItem) -> str:
    return item.processing.classification.profile if item.processing else str(item.profile)


def identifiers(item: ContentItem) -> set[str]:
    values = [item.title, str(item.url), *item.metadata.get("cve_ids", [])]
    return {match.upper() for value in values if isinstance(value, str) for match in IDENTIFIER.findall(value)}


def release(item: ContentItem) -> tuple[str, str, bool] | None:
    repo, tag = item.metadata.get("repo"), item.metadata.get("tag")
    if item.source_type.value == "github" and isinstance(repo, str) and isinstance(tag, str):
        return repo.casefold(), tag, bool(item.metadata.get("prerelease"))
    return None


def conflicting_events(first: ContentItem, second: ContentItem) -> bool:
    if profile_id(first) != profile_id(second):
        return True
    a, b = identifiers(first), identifiers(second)
    a_cves = {value for value in a if value.startswith("CVE-")}
    b_cves = {value for value in b if value.startswith("CVE-")}
    if a_cves and b_cves and a_cves != b_cves:
        return True
    if a and b and a.isdisjoint(b):
        return True
    a, b = release(first), release(second)
    return bool(a and b and a != b)


def canonical_url(value: object) -> str:
    parts = urlsplit(str(value))
    host = (parts.hostname or "").casefold().removeprefix("www.")
    if host == "opennet.ru":
        number = parse_qs(parts.query).get("num", [None])[0]
        short = re.fullmatch(r"/(\d+)/?", parts.path)
        if not number and short:
            number = short.group(1)
        if number and number.isdigit() and (parts.path == "/opennews/art.shtml" or short):
            return f"opennet.ru/news/{number}"
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.casefold().startswith("utm_") and k.casefold() not in {"fbclid", "gclid"}]
    return urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(), parts.path.rstrip("/"), urlencode(sorted(query)), ""))


def _member(item: ContentItem) -> dict:
    return {
        "id": item.id, "title": item.title, "url": str(item.url),
        "identifiers": sorted(identifiers(item)),
        "version": release(item)[1] if release(item) else None,
    }


def record_members(primary: ContentItem, items: list[ContentItem]) -> None:
    """Keep provenance even when semantic dedup already combined sources."""
    members = {}
    for item in items:
        rows = item.metadata.get("digest_members") or [_member(item)]
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("url"), str):
                members.setdefault((row.get("id"), row["url"]), dict(row))
    primary.metadata["digest_members"] = list(members.values())


def _score(item: ContentItem) -> float:
    analysis = item.processing.analysis if item.processing else None
    return analysis.score if analysis and analysis.score is not None else -1


def _package(item: ContentItem) -> tuple[str, str] | None:
    if item.source_type.value != "security":
        return None
    packages = item.metadata.get("security_packages")
    if packages is None:
        try:
            advisory = json.loads(item.content or "")
            packages = [v.get("package", {}) for v in advisory.get("vulnerabilities", [])]
        except (ValueError, AttributeError, TypeError):
            return None
    if not isinstance(packages, list):
        return None
    if any(not isinstance(p, dict) or not isinstance(p.get("ecosystem"), str)
           or not isinstance(p.get("name"), str) for p in packages):
        return None
    keys = {(p["ecosystem"], p["name"]) for p in packages}
    if len(keys) != 1:
        return None
    ecosystem, name = next(iter(keys))
    return (ecosystem, name) if isinstance(ecosystem, str) and isinstance(name, str) and ecosystem and name else None


def _collapse(items: list[ContentItem], kind: str | None = None, name: str | None = None) -> ContentItem:
    primary = max(items, key=_score).model_copy(deep=True)
    record_members(primary, items)
    packages = {_package(item) for item in items}
    packages.discard(None)
    if packages:
        primary.metadata["security_packages"] = [
            {"ecosystem": package[0], "name": package[1]} for package in sorted(packages)
        ]
    parts = [split_content(item.content) for item in items]
    main = "\n\n".join(f"--- Source: {item.url} ---\n{part.main}" for item, part in zip(items, parts) if part.main)
    comments = "\n\n".join(part.comments for part in parts if part.comments)
    primary.content = main + (f"\n\n{COMMENTS_MARKER}\n{comments}" if comments else "") or primary.content
    if kind:
        primary.metadata["digest_group"] = {"kind": kind, "name": name, "count": len(items)}
        members = primary.metadata["digest_members"]
        context = "\n".join(
            f"{row.get('version') or ', '.join(row['identifiers']) or row['title']}: {row['url']}"
            for row in members
        )
        primary.content = (
            f"Related {kind} for {name}. Each entry remains distinct.\n{context}\n\n"
            + (primary.content or "")
        )
    return primary


def group_digest_stories(items: list[ContentItem]) -> list[ContentItem]:
    """Deduplicate within profiles, then bundle explicit package/release families."""
    ordered = sorted(items, key=_score, reverse=True)
    ranks = {}
    for position, item in enumerate(ordered):
        ranks.setdefault((profile_id(item), item.id, str(item.url)), position)
    groups = []
    for item in ordered:
        title = " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", item.title).casefold()))
        match = None
        for group in groups:
            primary = group[0]
            if profile_id(primary) != profile_id(item) or any(conflicting_events(member, item) for member in group):
                continue
            same_url = canonical_url(primary.url) == canonical_url(item.url)
            a_ids, b_ids = identifiers(primary), identifiers(item)
            a_cves = {value for value in a_ids if value.startswith("CVE-")}
            b_cves = {value for value in b_ids if value.startswith("CVE-")}
            same_id = bool(a_ids & b_ids) and (
                a_ids == b_ids or (len(a_cves) == len(b_cves) == 1 and a_cves == b_cves)
            )
            primary_title = " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", primary.title).casefold()))
            same_title = len(title) >= 24 and len(title.split()) >= 4 and title == primary_title and bool(re.search(r"\b\d+\.\d+", item.title))
            if same_url or same_id or same_title:
                match = group
                break
        if match is None:
            groups.append([item])
        else:
            match.append(item)
    deduped = [_collapse(g) if len(g) > 1 else g[0].model_copy(deep=True) for g in groups]
    families = defaultdict(list)
    result = []
    for item in deduped:
        if item.metadata.get("digest_group"):
            result.append(item)
            continue
        version, package = release(item), _package(item)
        day = item.published_at.astimezone(timezone.utc).date().isoformat()
        if version:
            key = (profile_id(item), day, "releases", version[0], version[2])
            name = version[0]
        elif package:
            key = (profile_id(item), day, "advisories", *package)
            name = f"{package[1]} ({package[0]})"
        else:
            result.append(item)
            continue
        families[(key, name)].append(item)
    for (key, name), members in families.items():
        for offset in range(0, len(members), MAX_BUNDLE_MEMBERS):
            chunk = members[offset:offset + MAX_BUNDLE_MEMBERS]
            result.append(_collapse(chunk, key[2], name) if len(chunk) > 1 else chunk[0])
    return sorted(result, key=lambda item: (
        -_score(item), ranks[(profile_id(item), item.id, str(item.url))]
    ))


def digest_title(item: ContentItem, language: str, fallback: str) -> str:
    if item.metadata.get("category") == "cve-poc" and item.metadata.get("poc"):
        cve = ", ".join(item.metadata.get("cve_ids", []))
        label = "PoC не проверен" if language == "ru" else "PoC unverified"
        context = item.metadata["poc"].get("context_title", item.title)
        context = re.sub(rf"^{re.escape(cve)}[\s:—-]*", "", str(context), flags=re.I)
        return f"{cve}: {label} — {context}"
    group = item.metadata.get("digest_group")
    if not isinstance(group, dict) or group.get("kind") not in {"releases", "advisories"}:
        return fallback
    name, count = group["name"], group["count"]
    if language == "ru":
        noun = "Релизы" if group["kind"] == "releases" else "Бюллетени безопасности"
        return f"{noun} {name} — {count}"
    noun = "releases" if group["kind"] == "releases" else "security advisories"
    return f"{name}: {count} {noun}"
