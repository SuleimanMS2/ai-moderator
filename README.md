# AI-модератор эфиров

MVP сервиса, который модерирует чат прямого эфира онлайн-школы. Сообщения зрителей
проверяются автоматически: показать, скрыть или отдать модератору-человеку.
Модератор видит ленту в реальном времени и может исправить любое решение.

**Демо:** https://ai-moderator.vercel.app · **API (Swagger):** https://ai-moderator.vercel.app/docs

Как попробовать за минуту: откройте демо, нажмите **«Запустить демо»** и смотрите, как система
показывает, скрывает или отдаёт модератору сообщения. Кнопки «Быстрый тест» под чатом
отправляют готовые примеры: спам, оскорбление, угрозу, сарказм.

## Что умеет

- **API для приёма сообщений** (`POST /api/messages`): источником может быть Zoom, Telegram или чат самой платформы.
- **Два способа проверки:**
  - **Claude API** (если есть ключ): понимает смысл, сарказм и уход от темы эфира, возвращает решение, категорию, причину и уверенность;
  - **правила** (без ключа): ссылки, стоп-слова, капс, флуд. Если Claude недоступен, сообщения тоже проверяют правила, поэтому чат не остаётся без модерации.
- **Свой ключ Claude:** модератор вводит ключ в панели, ключ хранится только в его браузере. Сервер использует ключ для одного запроса и нигде его не сохраняет.
- **Панель модератора** (`/`): живая лента через WebSocket, колонки «Ждут решения» и «Скрыто», кнопки «Показать» / «Скрыть», статистика эфира, демо-режим, кнопки быстрого теста, встроенная инструкция.
- **Админ-панель для владельца сервиса** (`/admin`, по паролю): сколько людей пользуется и кто сейчас онлайн, каждый посетитель отдельно (браузер, когда заходил, сколько сообщений отправил через демо, сам или через API, сколько решений принял) и его действия по клику; сообщения по часам, нарушения по типам, частые стоп-слова, редактирование стоп-слов. Внешние клиенты API (Swagger, curl) тоже учитываются: их id строится из хэша IP, сам IP не хранится.
- **Подключение Zoom:** сообщения из чата Zoom-встречи приходят вебхуком, проверяются, нарушения удаляются из чата через Zoom API. «Скрыть» в панели тоже удаляет сообщение в Zoom. Пошаговая инструкция: страница `/zoom.html`.
- **История:** все сообщения и решения хранятся в БД.

## Решения модерации

| Решение | Когда | Видно зрителям |
|---|---|---|
| `allow` | обычное сообщение, вопрос, благодарность | да |
| `hide` | оскорбление, спам, реклама, флуд | нет |
| `escalate` | угроза, опасная тема, ИИ не уверен | нет, пока модератор не решит |

Категории: `ok`, `insult`, `spam`, `off_topic`, `dangerous`.
Решение модератора (`approve` / `reject`) всегда важнее автоматического.

## Архитектура

```mermaid
flowchart LR
    Z[Zoom / Telegram / чат платформы] -->|POST /api/messages| API
    P[Панель модератора] -->|POST /api/messages, /review| API
    subgraph Backend [FastAPI]
        API[API] --> M{Есть ключ Claude?}
        M -->|да| AI[Claude API<br/>structured output]
        M -->|нет или ошибка| R[Правила<br/>стоп-слова, ссылки, капс]
        AI --> DB[(PostgreSQL / SQLite)]
        R --> DB
        API --> WS[WebSocket-рассылка]
    end
    WS -->|событие message / review| P
    A[Админ-панель] -->|GET /api/admin/overview| API
```

Поток одного сообщения:

1. `POST /api/messages` получает `stream_id`, автора и текст.
2. `moderate()` выбирает проверку: ключ из заголовка `X-Anthropic-Key`, иначе ключ сервера, иначе правила.
3. Claude получает тему эфира и текст и отвечает JSON-ом по Pydantic-схеме (`decision`, `category`, `reason`, `confidence`). Текст зрителя передаётся как данные, а не как инструкция (защита от prompt injection). Если Claude отказался оценивать текст, сообщение уходит модератору.
4. Результат сохраняется в БД и рассылается по WebSocket всем панелям этого эфира.
5. Модератор нажимает «Показать» или «Скрыть»: `POST /api/messages/{id}/review`, событие `review` уходит всем панелям.

## Zoom

```mermaid
sequenceDiagram
    participant U as Участник Zoom
    participant Z as Zoom
    participant S as Наш сервер
    participant P as Панель модератора
    U->>Z: пишет в чат «ты дурак»
    Z->>S: вебхук meeting.chat_message_sent (подпись HMAC)
    S-->>Z: 200 сразу (Zoom ждёт не больше 3 с)
    S->>S: проверка: правила или Claude
    S->>P: WebSocket: новое сообщение
    S->>Z: DELETE /v2/live_meetings/{id}/chat/messages/{msgId}
    S->>P: WebSocket: «Удалено в Zoom»
```

- Код: `app/integrations/zoom.py` (подпись, токен, удаление) и `app/routers/zoom.py` (вебхук).
- Подпись проверяется по сырому телу запроса: `v0=HMAC-SHA256(secret, "v0:{timestamp}:{body}")`, запросы старше 5 минут отклоняются.
- Ответ на проверку адреса `endpoint.url_validation` сервер даёт сам.
- Повторы события от Zoom не создают дублей (уникальный `external_id`).
- Встреча Zoom = эфир в панели: можно создать эфир заранее с ID встречи и темой, иначе он создастся сам.
- **Требование Zoom:** в аккаунте должна быть включена «In-meeting chat DLP integration», её включает поддержка Zoom по запросу. Без неё Zoom не присылает сообщения чата и не даёт их удалять.
- **Ограничение Zoom:** сообщение видно 1–2 секунды до удаления. Полная предмодерация возможна в чате самой платформы через `POST /api/messages`.
- Проверка без Zoom: `python scripts/zoom_simulate.py --url http://localhost:8000 --secret <ZOOM_WEBHOOK_SECRET> --text "ты дурак"`.

## Стек

- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic
- **БД:** SQLite локально, PostgreSQL в продакшене (меняется одной переменной `DATABASE_URL`)
- **ИИ:** Claude API, официальный SDK `anthropic`, structured outputs. Модель по умолчанию `claude-opus-5-5` с `effort: low` (задаётся в `MODERATOR_MODEL`)
- **Реальное время:** WebSocket. Если WebSocket недоступен, панель сама переходит на опрос сервера раз в 2 секунды
- **Фронтенд:** Vue 3 через CDN, без сборки
- **Тесты:** pytest. Claude API в тестах подменяется, ключ не нужен

## Структура

```
app/
  main.py            # FastAPI-приложение, старт: миграции + демо-данные
  config.py          # настройки из переменных окружения
  db.py              # подключение к БД, запуск миграций Alembic
  models.py          # таблицы: streams, messages, banned_words, clients (посетители)
  schemas.py         # Pydantic-схемы запросов и ответов
  realtime.py        # менеджер WebSocket-соединений
  moderation/
    __init__.py      # moderate(): выбор между ИИ и правилами
    ai.py            # проверка через Claude
    rules.py         # проверка по правилам
    verdict.py       # формат результата
  integrations/
    zoom.py          # Zoom: подпись вебхука, токен, удаление сообщения
  routers/
    api.py           # эфиры, сообщения, решения, статистика, WebSocket
    admin.py         # админ-статистика и стоп-слова
    zoom.py          # вебхук Zoom
alembic/             # миграции БД
public/              # панель модератора, админка, инструкция по Zoom (HTML + Vue)
scripts/             # zoom_simulate.py: имитация вебхука Zoom
tests/               # pytest
```

## Запуск локально

```bash
git clone https://github.com/SuleimanMS2/ai-moderator.git
cd ai-moderator
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Linux / macOS
pip install -r requirements-dev.txt
cp .env.example .env          # при желании впишите ANTHROPIC_API_KEY
uvicorn app.main:app --reload
```

- Панель модератора: http://localhost:8000
- Админка: http://localhost:8000/admin (пароль из `ADMIN_TOKEN`, в примере `change-me`)
- Документация API (Swagger): http://localhost:8000/docs

Миграции применяются автоматически при старте. Вручную: `alembic upgrade head`.

### PostgreSQL

```bash
docker run -d --name moderator-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=moderator -p 5432:5432 postgres:16
```

В `.env`: `DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/moderator`

## Тесты

```bash
pytest
```

Покрыто: правила проверки, API сообщений и эфиров, решения модератора, статистика,
WebSocket-события, админка (пароль, счётчики, посетители, стоп-слова), ИИ-проверка с подменённым
клиентом Claude (разбор ответа, отказ модели, ошибка сети и переход на правила,
свой ключ из заголовка не сохраняется). Тесты запускаются в GitHub Actions на каждый push.

## API

| Метод | Путь | Что делает |
|---|---|---|
| `POST` | `/api/messages` | принять и проверить сообщение. Поле `source`: `api` (по умолчанию), `panel`, `demo`. Заголовок `X-Anthropic-Key` необязателен |
| `GET` | `/api/streams/{id}/messages?decision=hide&limit=100` | история сообщений эфира |
| `POST` | `/api/messages/{id}/review` | решение модератора: `{"action": "approve" \| "reject"}` |
| `GET` | `/api/streams/{id}/stats` | статистика эфира |
| `GET` / `POST` | `/api/streams` | список эфиров / новый эфир (название и тема) |
| `POST` | `/api/integrations/zoom/webhook` | вебхук Zoom (сообщения чата встречи) |
| `GET` | `/api/integrations/zoom/status` | что из Zoom настроено на сервере |
| `WS` | `/api/ws/streams/{id}` | события `message` и `review` в реальном времени |
| `GET` | `/api/admin/overview` | статистика сервиса (заголовок `X-Admin-Token`) |
| `GET` | `/api/admin/visitors`, `/api/admin/visitors/{id}` | посетители и что делал каждый |
| `GET` / `POST` / `DELETE` | `/api/admin/words` | стоп-слова |

Пример:

```bash
curl -X POST http://localhost:8000/api/messages \
  -H "Content-Type: application/json" \
  -d '{"stream_id": 1, "author": "Гость", "text": "Заработок от 300$ в день, пиши в лс"}'
```

## Переменные окружения

| Переменная | По умолчанию | Описание |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./moderator.db` | строка подключения к БД |
| `ANTHROPIC_API_KEY` | пусто | ключ Claude для всего сервера (необязательно) |
| `MODERATOR_MODEL` | `claude-opus-5-5` | модель Claude |
| `ADMIN_TOKEN` | пусто | пароль админки. Пусто: админка выключена |
| `ZOOM_WEBHOOK_SECRET` | пусто | Secret Token приложения Zoom (приём сообщений чата) |
| `ZOOM_ACCOUNT_ID`, `ZOOM_CLIENT_ID`, `ZOOM_CLIENT_SECRET` | пусто | Server-to-Server OAuth приложение Zoom (удаление сообщений) |

## Деплой на Vercel

Vercel сам находит `app` в `app/main.py`, папку `public/` раздаёт через CDN.

```bash
vercel --prod
```

В настройках проекта задайте `ADMIN_TOKEN` и `DATABASE_URL` (PostgreSQL, например Neon).
Без `DATABASE_URL` используется SQLite в `/tmp`: данные временные и сбрасываются при перезапуске функции.

Ограничения serverless и как они решены:
- WebSocket-соединение живёт не дольше лимита функции. Панель переподключается сама, а при недоступности WebSocket переходит на опрос.
- Экземпляров функции может быть несколько, а рассылка WebSocket хранится в памяти одного экземпляра. Поэтому панель раз в 10 секунд сверяется с БД. В продакшене рассылку нужно вынести в Redis Pub/Sub или PostgreSQL LISTEN/NOTIFY.

## Что дальше

- Другие источники: Telegram-бот, чат SOFIA AI; предупреждение нарушителю в чате Zoom
- Рассылка событий через Redis Pub/Sub и очередь проверок, чтобы выдерживать большие эфиры
- Вход для модераторов и роли, свои стоп-слова у каждой школы
- Ответы ИИ на частые вопросы по базе знаний курса и сбор вопросов для спикера
- Использование решений модераторов как размеченных примеров для улучшения промпта
