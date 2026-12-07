# Project Discovery experiment

Этот fork проверяет Horizon как Project Discovery MVP. Work Radar теперь ищет
AIOps и AI-трансформацию инженерных и операционных процессов. Platform Radar
оценивает платформы разработки, DevOps, IDP, DevEx и delivery. Его внутренний ID
`personal-radar` сохранён для совместимости конфигурации и истории. Security
Radar сохраняет фокус на безопасности и актуальных CVE.

Источники и результаты проверки RSS описаны в [radar-sources.md](radar-sources.md).
Критерии оценки изменены в профилях, без изменения основного pipeline.
GitHub discovery независимо оценивает кандидата во всех трёх профилях через
`fan_out_profiles`. В остальных источниках список `profile` задаёт кандидатов:
классификатор выбирает один профиль. Это не независимая оценка во всех радарах.

## Boundaries

- OpenRouter is the only LLM endpoint; no Ollama or laptop connectivity is required.
- AI primary sources and engineering publications supplement general technology
  news. Fixed infrastructure releases, Kubernetes, Backstage and selfh.st route
  to Platform Radar. Broad sources use candidate routing by subject; dedicated
  advisories and security publications route to Security Radar.
- Public Telegram collection uses an explicit channel allowlist and web previews,
  without account credentials. It does not enumerate subscriptions or access
  private channels. The MTProto collector remains disabled.
- Security Radar prioritizes fresh, actionable CVEs with affected-version,
  exploitation, and remediation evidence. Its score is review priority, not
  proof that the deployed environment is vulnerable.
- Work, Platform and Security require a score of at least 6/10 and keep up to
  20 stories each. These are ceilings; weak items never fill unused places.
- A separate `security-poc` profile has a 5-item quota and the same 6/10 filter.
  The maximum is 65 stories across four notifications, with Telegram pagination
  when needed. See [security-poc.md](security-poc.md) for evidence and coverage limits.
- Radar profiles enable semantic deduplication and `digest.group_related`.
  Quotas count stories/bundles; individual CVEs, releases and source links are
  retained. See [digest-grouping.md](digest-grouping.md).
- Security feeds include Debian advisories, the Kubernetes official CVE feed,
  Habr Information Security and OpenNET. `sources.security` adds GitHub-reviewed
  advisories for Go, pip, npm and GitHub Actions and new CISA KEV entries. The full
  KEV catalog annotates CVE mentions across collected sources before AI scoring.
  CISA's official GitHub mirror is used if the canonical feed is unavailable.
  Each GitHub ecosystem has bounded cursor pagination (default 3 x 100 records).
  A reached page limit is a visible source failure, never a silent truncation.
  KEV uses the catalog addition date, and GitHub includes updated advisories.
  New dependencies require no extra package or token scopes.
- Output remains Horizon's local Markdown digest. No PostgreSQL or feedback workflow is added.
- Webhook validation is dry-run only. The example URL must never be used for a real send.

## Configure

```bash
cp data/config.radars.example.json data/config.json
cp .env.example .env
```

Set `OPENROUTER_API_KEY` in the untracked `.env`. The example fixes `OPENROUTER_MODEL=openai/gpt-4.1-mini` so all radars use the same model; change it deliberately when comparing model quality. Do not commit `.env`.

## Validate without sending

```bash
OPENROUTER_MODEL=openai/gpt-4.1-mini \
HORIZON_WEBHOOK_URL=https://example.com/horizon-dry-run \
uv run horizon-webhook --config data/config.radars.example.json --lang ru --dry-run
```

This renders the exact request locally and sends no HTTP request.

## Run the collection experiment

```bash
uv run horizon --config data/config.radars.example.json --hours 24
```

The digest is written to `data/summaries/horizon-YYYY-MM-DD-ru.md`.

## Compare Work and Platform Radar

```bash
uv run python scripts/compare_radars.py \
  data/summaries/horizon-YYYY-MM-DD-ru.md \
  --output data/summaries/radar-comparison-YYYY-MM-DD.md
```

Review paired URLs, score deltas, and the explanation/unknowns in both sections. Review Security Radar separately for CVE freshness, affected-version evidence, exploit status, and actionable remediation. Only after several representative runs should the experiment decide whether the single 0-10 score is sufficient, whether additional collector fan-out is needed, and whether PostgreSQL or feedback is justified.

The comparison helper accepts both current names and historical Work/Personal
headings. `--platform-name` is the preferred option; `--personal-name` remains
an alias for existing commands. Scores before and after the profile change use
different criteria and should not be treated as a single time series.

## Container image

The fork's CI is prepared to publish `ghcr.io/mfominov/horizon` only from the
default branch or a `v*` tag after all test and security jobs pass. See
[`docs/container-publishing.md`](container-publishing.md) for tags, provenance,
visibility, and deployment boundaries.
