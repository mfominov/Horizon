from scripts.compare_radars import parse_profile, render_comparison


DIGEST = """# Horizon Daily - 2026-11-17

## Work Radar

### [Useful Project](https://example.com/useful) ⭐️ 8/10

Work review.

### [Enterprise Only](https://example.com/enterprise) ⭐️ 7/10

Work review.

## Personal Radar

### [Useful Project](https://example.com/useful/) ⭐️ 9/10

Personal review.

### [Home Lab Only](https://example.com/home) ⭐️ 6/10

Personal review.
"""


def test_compare_radars_matches_urls_and_reports_unpaired_items():
    work = parse_profile(DIGEST, "Work Radar")
    personal = parse_profile(DIGEST, "Personal Radar")

    comparison = render_comparison(work, personal)

    assert "| [Useful Project](https://example.com/useful) | 8 | 9 | -1 |" in comparison
    assert "Compared URLs: 1." in comparison
    assert "Work-only URLs: 1." in comparison
    assert "Platform-only URLs: 1." in comparison


def test_current_and_historical_profile_headings_are_compatible():
    current = DIGEST.replace("## Work Radar", "## Work Radar — AIOps и трансформация").replace(
        "## Personal Radar", "## Platform Radar"
    )
    assert parse_profile(current, "Work Radar") == parse_profile(DIGEST, "Work Radar")
    assert parse_profile(current, "Platform Radar") == parse_profile(DIGEST, "Platform Radar")
    assert parse_profile(current, "Personal Radar") == parse_profile(DIGEST, "Personal Radar")


def test_explicit_heading_takes_precedence_over_aliases():
    combined = DIGEST + "\n## Platform Radar\n\n### [New](https://example.com/new) ⭐️ 9/10\n"
    assert set(parse_profile(combined, "Platform Radar")) == {"https://example.com/new"}
    assert set(parse_profile(combined, "Personal Radar")) == {
        "https://example.com/useful", "https://example.com/home"
    }
