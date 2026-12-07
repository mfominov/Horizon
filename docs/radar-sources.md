# Источники Work / Platform / Security

Конфигурационный эксперимент начат 30 ноября 2026 года. С 7 декабря лимит — до 20
тем на каждый радар, отдельно до 5 PoC для CVE, порог 6/10; общий лимит отключён.
Подробности: [контракт компактных радаров](security-poc.md).
Это предел выдачи, а не числа запросов
к LLM. С расширением источников стоимость и длительность обработки могут вырасти.

## Work Radar — AIOps и трансформация

Ценность материала определяется конкретным изменением работы: анализом
инцидентов, снижением toil, автоматизацией, инженерными AI-агентами, внедрением
AI в организацию и проверяемым эффектом. Обычный релиз инфраструктурного
инструмента без связи с AI имеет слабое соответствие этому профилю.

- Основные AI-источники: OpenAI News, Google DeepMind, Hugging Face и Simon Willison.
- Технологии и внедрение: MIT Technology Review, TechCrunch, The Verge,
  The Pragmatic Engineer.
- Пересекающиеся темы: Grafana, CNCF, Cloudflare, GitHub Changelog.

## Platform Radar

Внутренний ID остаётся `personal-radar`. Профиль оценивает платформы разработки,
IDP, каталоги сервисов, golden paths, self-service, DevEx, CI/CD, GitOps,
Kubernetes, IaC, observability и интеграцию инструментов. Сам по себе self-hosting
не является достаточным основанием для высокой оценки.

- Kubernetes Blog, CNCF, Backstage Blog, selfh.st, Grafana, Cloudflare,
  GitHub Changelog, OpenNET.
- Релизы Deckhouse, Kubernetes, NetBird, wg-easy, Backstage, Argo CD,
  Crossplane, Cilium и OpenTelemetry Collector направлены только сюда.
- Simon Willison, Hugging Face и The Pragmatic Engineer дают контекст
  инструментов разработки и организации инженерной работы.

## Security Radar

Сохраняются CISA advisories и KEV, Ubuntu, Debian, Kubernetes CVE, GitHub Security,
GitHub Advisory Database, Google Project Zero и Habr ИБ. Для MSRC используется
прямой SUG JSON API вместо RSS; [границы и проверка](msrc-advisories.md).
Добавлены
PortSwigger Research, Trail of Bits, BleepingComputer и Krebs on Security.
OpenNET, Cloudflare и широкие технологические источники также допускают
классификацию в Security. Новостная публикация не заменяет бюллетень вендора:
важны ссылки на первоисточник, затронутые версии, эксплуатация и исправление.

## Общие источники и маршрутизация

Hacker News, OSSInsight, Google News, LinkedIn inbox и публичный Telegram
допускают все три профиля. В RSS и обычных collectors список `profile` означает
выбор одного профиля классификатором. Только GitHub personalized discovery
использует независимую оценку во всех трёх через `fan_out_profiles=true`.

Work/Platform получают отдельные оценки одного проекта из GitHub, а совпадения
URL внутри разных профилей сохраняются. Независимая классификация всех RSS
сразу в несколько профилей потребовала бы отдельного изменения pipeline.

## Проверка новых лент

Проверка с рабочей машины 30 ноября: HTTP 200 и XML с записями получены для
TechCrunch, The Verge, MIT Technology Review, Simon Willison, Hugging Face,
OpenAI News, DeepMind, The Pragmatic Engineer, GitHub Changelog, Backstage,
MSRC, PortSwigger, Trail of Bits, BleepingComputer и Krebs. Это проверка
доступности и XML, не доказательство доступности с VPS или качества LLM-отбора.

Следующие ленты добавлены с `enabled: false` после повторных таймаутов HTTP/TLS:
WIRED, Ars Technica, Martin Fowler, AWS Architecture, AWS Cloud Operations,
AWS Security, AWS What's New и The Hacker News. Перед включением проверить
доступность с VPS и разбор записей. Таймаут не означает отсутствие RSS у издания.

## Telegram без пользовательской сессии

Публичные каналы с веб-превью доступны через `sources.telegram.channels`.
На рабочей машине текущий collector успешно прочитал 3 поста `devops_fm`
и 10 постов `poxek` за окно 7 дней. `poxek` добавлен по явному указанию
пользователя; лимит видимой выборки — 10 постов за запуск. Обработка дайджеста
по-прежнему использует окно 24 часа. Проверка не отправляла уведомления и не обращалась к LLM.
Это ограниченная выборка видимой страницы, не полная история подписок.
Пользователь выгрузил из общей папки 55 публичных адресов. Проверка текущим
collector 30 ноября 2026 года подтвердила веб-превью у всех 55; из видимых
последних 10 сообщений каждого канала разобраны 47 текстовых постов за 24 часа.
Все адреса включены без дублирования `poxek`, существующий `devops_fm` сохранён:
итого 56 уникальных источников. Полный список и границы проверки —
[telegram-public-channels.md](telegram-public-channels.md).

Business bot работает с выбранными **личными диалогами**. Он не получает
пользовательские подписки, группы или историю сторонних каналов. Поэтому
подключение Business не заменяет MTProto для этой задачи. Horizon пока не
собирает `business_message`; подключение Business в Telegram само по себе
не включает такой сборщик.

Официальные ограничения: [получатели Business bot](https://core.telegram.org/constructor/inputBusinessBotRecipients)
и [подключённые Business bots](https://core.telegram.org/api/bots/connected-business-bots).
