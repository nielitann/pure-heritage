# Чистое наследие (Pure Heritage)

Веб-портал на Flask + PostgreSQL для проекта по сохранению и реставрации памятников и культурного наследия: новости по категориям, карта/список объектов с голосованием, предложения новых памятников, обратная связь с уведомлением в Telegram и админка. Делался с помощью **Antigravity / Gemini** — с нейросетью получилось быстро собрать и бэкенд на `asyncpg`, и все шаблоны, и админ-панель без лишней возни.

## Как устроен проект

Вся логика крутится вокруг `app.py` (Flask с асинхронными запросами к PostgreSQL через `asyncpg`) и Jinja2-шаблонов в `templates/`.

### База данных (создаётся в `init_db()`)
- `feedback` — заявки и сообщения с формы обратной связи (`name`, `email`, `message_type`, `message`).
- `news` — новости, разбитые по секциям `restored`, `upcoming` и `latest` (главная картинка + массив `additional_images`).
- `monuments` — памятники с координатами (`latitude`, `longitude`), городом, статусом (`not_evaluated`, `requires_restoration`, `restored`), фотками и счётчиками голосов (`votes_restore`, `votes_keep`).
- `proposed_monuments` — предложенные пользователями новые точки/объекты.
- `votes` — таблица голосов с уникальным ключом `(monument_id, session_id)`, чтобы не накручивали с одной сессии.

### Основные маршруты и фичи
- **`/`** — главная страница: последние новости по трём разделам, счётчики городов/отреставрированных объектов и блок голосования.
- **`/latest-news`**, **`/restored-news`**, **`/upcoming-news`** — полные ленты по каждой категории новостей.
- **`/send_message`** — сохраняет сообщение в PostgreSQL и сразу шлёт уведомление в Telegram-чат через Bot API (`httpx`).
- **API памятников** (`/api/monuments`, `/api/proposed-monuments/...`): добавление, обновление, удаление, подсчёт предложений и голосование.
- **`/admin` и `/admin/login`**: вход в админку (авторизация идёт через отдельную БД `feedback_bot` в `get_auth_db_conn()`), загрузка новостей с картинками через `secure_filename` в `static/images/`.
- **Защита / экстренный режим (`/check_flash_drive`)**: прикольная фича с проверкой аппаратного ключа по серийным номерам подключённых дисков (`wmic logicaldisk` на Windows / `lsblk` на Linux) — сверяет SHA-256 хеш с `FLASH_HASH` из `.env` и отдаёт `DESTRUCT_KEY`.

## Стек

- Python 3.10+, Flask
- PostgreSQL + `asyncpg`
- `httpx` (асинхронная отправка уведомлений в Telegram)
- `python-dotenv`
- HTML/CSS/JS в `static/` и `templates/`

## Запуск локально

1. Создаём виртуальное окружение и ставим зависимости:

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

2. Поднимаем PostgreSQL и создаём `.env` на основе `.env.example`:

```env
SECRET_KEY=change_me
DB_HOST=localhost
DB_PORT=5432
DB_NAME=pure_heritage
DB_USER=postgres
DB_PASSWORD=change_me
TELEGRAM_TOKEN=
CHAT_ID=
DESTRUCT_KEY=
FLASH_HASH=
ADMIN_IP=127.0.0.1
DEFAULT_ADMIN_USER=admin
DEFAULT_ADMIN_PASSWORD=change_me
```

> Также в `get_auth_db_conn()` ожидается база `feedback_bot` с таблицей `users` — если запускаете с нуля, создайте её рядом или поправьте имя БД в `app.py`.

3. Запускаем приложение:

```bash
python app.py
```

Сайт поднимется на `http://localhost:5000`.
