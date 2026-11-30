# Публичные Telegram-источники

Пользователь передал список 55 каналов из общей папки через Telegram Web K
30 ноября 2026 года. В репозиторий перенесены только публичные адреса и названия:
ключи сессии, сообщения личных чатов и сырые консольные логи не сохранялись.

## Проверка и настройки

- Все 55 адресов получили HTTP 200 и страницу с публичными сообщениями.
- Проверялся текущий `TelegramScraper` в локальном Docker, по 5 запросов одновременно.
- Из видимых последних 10 сообщений каждого канала разобраны 47 текстовых
  постов за предшествующие 24 часа. Это число относится только к этой проверке.
- Каналы без свежих постов остаются включёнными: отсутствие новостей не означает
  недоступность источника.
- В конфигурации всего 56 уникальных каналов: эти 55 и ранее настроенный
  `devops_fm`. `poxek` уже был в конфигурации и повторно не добавлялся.
- Выборка ограничена последними 10 сообщениями на канал; у `devops_fm` сохранён
  прежний лимит 4. Медиа без текста пропускаются текущим collector.
- Каждый пост классифицируется в один из Work / Platform / Security.
  Лимиты результата остаются 30/30/30, не являются лимитами LLM-запросов.
- Проверка не использовала аккаунт Telegram, OpenRouter, отправку уведомлений
  или сервер. Доступность с VPS, полный охват истории и качество LLM-отбора
  этой проверкой не подтверждены.
- Конфигурация содержит явный снимок allowlist. Будущие изменения общей папки
  автоматически не синхронизируются; повторная выгрузка обновляет список отдельно.

## Каналы из папки

- [/b/openlibrecommunity](https://t.me/openlibrecommunity) — `@openlibrecommunity`.
- [Pangolin Community](https://t.me/pangolindb) — `@pangolindb`.
- [Митап МКБ "От ЦОДа до ПРОДа"](https://t.me/meetup_MKB) — `@meetup_MKB`.
- [about:performance](https://t.me/troubleperf) — `@troubleperf`.
- [Конференция БеКон](https://t.me/bekon_conf) — `@bekon_conf`.
- [Об DevOps и архитектуру](https://t.me/devops_architecture) — `@devops_architecture`.
- [The Last of 9s](https://t.me/r9yo11yp9e) — `@r9yo11yp9e`.
- [Deckhouse | Для инженеров](https://t.me/deckhouse_news) — `@deckhouse_news`.
- [Кубернетичек](https://t.me/k8sjust) — `@k8sjust`.
- [Luntry — безопасность контейнеров](https://t.me/luntry_official) — `@luntry_official`.
- [Kubernative by Palark | Kubernetes news and goodies](https://t.me/kubernative) — `@kubernative`.
- [realmanual.ru](https://t.me/realmanual) — `@realmanual`.
- [Прогер](https://t.me/proger3) — `@proger3`.
- [Useful Tools | Linux | GitOps | DevOps](https://t.me/gitgate) — `@gitgate`.
- [Positive Technologies](https://t.me/Positive_Technologies) — `@Positive_Technologies`.
- [DevOps](https://t.me/i_DevOps) — `@i_DevOps`.
- [CodeScoring Updates](https://t.me/codescoring) — `@codescoring`.
- [Postgres Professional](https://t.me/postgres_pro) — `@postgres_pro`.
- [Солдатов в Телеграм](https://t.me/soldatov_in_telegram) — `@soldatov_in_telegram`.
- [Управление Уязвимостями и прочее](https://t.me/avleonovrus) — `@avleonovrus`.
- [Сетевой архитектор](https://t.me/net_arch) — `@net_arch`.
- [Bash Days | Linux | DevOps](https://t.me/bashdays) — `@bashdays`.
- [I’m CTO, bitch](https://t.me/ctobtch) — `@ctobtch`.
- [ServerAdmin.ru](https://t.me/srv_admin) — `@srv_admin`.
- [ВИЛСАКОМ РЕД / WYLSACOM RED](https://t.me/Wylsared) — `@Wylsared`.
- [Эшер II. A+](https://t.me/usher2) — `@usher2`.
- [DevOps&SRE Library](https://t.me/devopslibrary) — `@devopslibrary`.
- [ДЕВОПСИНА | DevOps | Linux](https://t.me/devopsina) — `@devopsina`.
- [DevOps Deflope News](https://t.me/devops_deflope) — `@devops_deflope`.
- [Мониторим ИТ](https://t.me/monitorim_it) — `@monitorim_it`.
- [k8s (in)security](https://t.me/k8security) — `@k8security`.
- [DOFH - DevOps from hell](https://t.me/DOFH_ru) — `@DOFH_ru`.
- [DevSecOps Talks](https://t.me/devsecops_weekly) — `@devsecops_weekly`.
- [∏ρØƒuñçτØρ Øπτµç∑ | 👁‍🗨››››](https://t.me/profunctor_io) — `@profunctor_io`.
- [Сливакер](https://t.me/slivaker_it) — `@slivaker_it`.
- [Библиотека девопса | DevOps, SRE, Sysadmin](https://t.me/devopsslib) — `@devopsslib`.
- [WMX | Web & API Security](https://t.me/WMXWAS) — `@WMXWAS`.
- [infosec](https://t.me/it_secur) — `@it_secur`.
- [Codeby](https://t.me/codeby_sec) — `@codeby_sec`.
- [GitHub Community](https://t.me/github) — `@github`.
- [Selectel](https://t.me/Selectel) — `@Selectel`.
- [Записки админа](https://t.me/SysadminNotes) — `@SysadminNotes`.
- [Технологический Болт Генона](https://t.me/tech_b0lt_Genona) — `@tech_b0lt_Genona`.
- [IT Friday](https://t.me/IT_Friday) — `@IT_Friday`.
- [Safety jacket](https://t.me/SafetyJacket) — `@SafetyJacket`.
- [DeusOps](https://t.me/deusops) — `@deusops`.
- [Похек](https://t.me/poxek) — `@poxek`.
- [UnderConf 2025](https://t.me/und3rc0nf) — `@und3rc0nf`.
- [Евгений Кокуйкин - Raft](https://t.me/kokuykin) — `@kokuykin`.
- [PWN AI](https://t.me/pwnai) — `@pwnai`.
- [Azalio_tech](https://t.me/azalio_tech) — `@azalio_tech`.
- [talismanovIT](https://t.me/talismanovIT) — `@talismanovIT`.
- [Kubernetes и кот Лихачева](https://t.me/Kubernetes_Likhachev) — `@Kubernetes_Likhachev`.
- [opennet.ru](https://t.me/opennet_ru) — `@opennet_ru`.
- [Путь SRE](https://t.me/sre_community) — `@sre_community`.

## Дополнительный существующий источник

- [DevOps FM](https://t.me/devops_fm) — `@devops_fm`.
