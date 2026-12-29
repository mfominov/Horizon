# Локальная сборка и публикация образов

Работает без GitHub Actions и его cache/artifacts: нужны Python 3, Git, Docker с Buildx и доступ к registry базовых образов.

```sh
make image-list
make image-build                         # linux/amd64, загрузка в локальный Docker
make image-build IMAGE_PLATFORM=linux/arm64
make image-push IMAGE_TAG=manual-20261229  # сборка и публикация, без деплоя
make image-publish IMAGE_TAG=manual-20261229 # синоним image-push
make image-push IMAGE_DRY_RUN=1           # показать команды; без Docker/публикации
```

По умолчанию тег `sha-<12 символов HEAD>`; `latest` автоматически не обновляется.
`image-build` выполняет `buildx build --load`, `image-push` — `buildx build --push`.
Повторный вызов push после build создаёт отдельную сборку; совпадение digest не предполагается.
Список `default_images` и все Dockerfile/context заданы в `image-build.json`.
Статус `explicit` в `make image-list` означает стендовый образ: его выбирают через `IMAGES`.

## Параметры

| Переменная | Значение |
|---|---|
| `IMAGES` | Имена из `make image-list`, разделённые пробелом или запятой; по умолчанию все default |
| `IMAGE_TAG` | Тег публикации или локальной загрузки |
| `IMAGE_PLATFORM` | Одна архитектура для локальной загрузки; по умолчанию `linux/amd64` |
| `IMAGE_PLATFORMS` | Архитектуры публикации через запятую; default задан в manifest |
| `IMAGE_REGISTRY` | По умолчанию `ghcr.io`; допустим `localhost:5000` |
| `IMAGE_NAMESPACE` | Namespace владельца, по умолчанию как в manifest |
| `IMAGE_REPOSITORY` | Полное имя без тега, только при выборе одного образа |
| `IMAGE_DRY_RUN` | `1`: печать команд, без сборки и публикации |

Пример с другим registry:

```sh
make image-push IMAGES=horizon IMAGE_REPOSITORY=registry.example/team/app IMAGE_TAG=manual-test
```

Здесь `horizon` заменяется именем из списка. Если в CI задан `vars.GHCR_IMAGE` или другой override,
передай тот же адрес через `IMAGE_REPOSITORY`. Доступ к этим repository variables локально не требуется.

Перед push выполни `docker login ghcr.io` (или login в выбранный registry).
Токен вводится через Docker credential store / `--password-stdin`, а не Makefile, build args или Git.
Для GHCR нужны права публикации package и, при необходимости, разрешение организации.
Для кросс-сборки установи Buildx builder с поддержкой нужных платформ; Docker Desktop обычно уже включает эмуляцию.
Публикация добавляет BuildKit SBOM/provenance; GitHub OIDC attestation и статус CI при этом не создаются.

Перед публикацией выполни проверки репозитория и проверку уязвимостей, предусмотренные его CI.
Эти targets не подменяют release gates, promotion, GitHub Release и deploy из devhint-tools.
Для контроллеров официальный SemVer release продолжает идти по существующему release contract;
для ручных сборок используй отдельные manual-теги и проверь digest перед использованием.
Сборка незакоммиченных изменений содержит их в context, хотя revision label указывает на HEAD;
для трассируемой публикации сначала закоммить исходники.

Digest после публикации:

```sh
docker buildx imagetools inspect REGISTRY/NAMESPACE/IMAGE:TAG
```

В deployment передавай проверенный `REGISTRY/NAMESPACE/IMAGE@sha256:...`.
Откат — использование предыдущего известного digest в отдельной процедуре deployment.

Проверка команд без registry:

```sh
python3 tests/test_local_images.py
make image-build IMAGE_DRY_RUN=1
make image-push IMAGE_DRY_RUN=1
```
