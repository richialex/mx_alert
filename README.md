# Spread MTF Terminal (MOEX + Alor OpenAPI + Telegram Alerts)

Веб-терминал для стат-арбитража на MOEX: перенос Pine Script индикатора [`spread_mtf.md`](spread_mtf.md) с поддержкой сетки до **6 графиков** в одном окне, авторизацией через **Telegram** и установкой **Telegram-алертов**.

---

## Возможности MVP

* **1-в-1 порт `spread_mtf.md`:** расчёт спреда (`Divide` / `Subtract` × `Multiplier`), полосы Боллинджера BB 1/2/3, мультитаймфреймовые расчёты (`f_stats` / `f_levels` / `f_htf` свечи старших ТФ на Canvas), заливка фона сигнала (`bgcolor`), таблица `ТФ | Уровень | σ (BB 1)` в правом нижнем углу и 6 MTF-алертов.
* **Сетка 1 / 2 / 4 / 6 окон:** пустое полотно при первом входе, добавление графиков по **1 тикеру** или **спредовых графиков** (2 тикера) до 6 окон, настройки сохраняются в SQLite.
* **Алерты и линейка кликом по графику:**
  * **Двойной клик ЛКМ** по графику — ставит горизонтальный алерт на выбранную цену (сервер отслеживает пересечение 24/7 и шлёт уведомление в Telegram).
  * **ПКМ по линии алерта** — снимает алерт.
  * **Зажать колёсико мыши** — линейка измерения роста/падения в `%` и барах.
* **Подключаемый источник котировок:**
  * **Alor OpenAPI** (`ALOR_REFRESH_TOKEN` в `.env`) — реальный поток без задержки через REST `/md/v2/history` + `wss://api.alor.ru/ws`.
  * **MOEX ISS + live-симулятор** (по умолчанию, пока нет токена Алор) — работает сразу после запуска.
* **Авторизация через Telegram:** официальный Telegram Login Widget (HMAC-SHA256 проверка подписи) + опциональный `DEV_AUTH_BYPASS` для локального запуска.

---

## Быстрый запуск из корня (единая точка входа)

Проект можно запускать **локально** одной командой/кликом или в **Docker**:

### Вариант 1: Одной командой / двойным кликом (Windows & Linux)
* **Windows:** запустите [`start.bat`](start.bat) (можно двойным кликом) или выполните в терминале из корня:
  ```bash
  python start.py
  ```
* Скрипт сам создаст `.env` из `.env.example` (если его ещё нет), при необходимости создаст `backend/.venv`, соберёт `frontend/dist` и поднимет сервер на `http://127.0.0.1:8000`.
* Дополнительные режимы:
  * `python start.py --dev` — режим разработки (backend `--reload` + Vite HMR на `http://127.0.0.1:5173`).
  * `python start.py --rebuild` — принудительно пересобрать фронтенд перед стартом.
  * `python start.py --docker` — собрать и запустить в Docker (`docker compose up --build`).
  * `python start.py --host 0.0.0.0 --port 8080` — задать свой хост и порт.

### Вариант 2: Раздельный запуск вручную (Backend + Frontend)

### 1. Конфигурация `.env`
Скопируйте `.env.example` в `.env`:
```bash
cp .env.example .env
```
По умолчанию в `.env.example` включён `DATA_PROVIDER=auto` и `DEV_AUTH_BYPASS=true` — всё запустится сразу без внешних ключей.

### 2. Backend (Python 3.11+)
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 3. Frontend (Node.js 20+)
В отдельном терминале:
```bash
cd frontend
npm install
npm run dev
```
Откройте `http://localhost:5173`.

---

## Подключение Alor OpenAPI (реалтайм MOEX без задержки)

1. Получите `Refresh Token` в кабинете разработчика [alor.dev](https://alor.dev/docs/).
2. Откройте `.env` и укажите:
   ```env
   DATA_PROVIDER=alor
   ALOR_REFRESH_TOKEN=ваш_refresh_token
   ALOR_EXCHANGE=MOEX
   ALOR_BOARD=TQBR
   ```
3. Перезапустите backend — бэкенд автоматически будет обновлять JWT через `https://oauth.alor.ru/refresh`, подгружать историю через `/md/v2/history` и стримить живые бары через `wss://api.alor.ru/ws` (`BarsGetAndSubscribe`).

---

## Подключение Telegram-бота (авторизация + алерты)

1. Создайте бота у [@BotFather](https://t.me/BotFather) (`/newbot`), получите токен и имя бота (без `@`).
2. Для **Telegram Login Widget** выполните в `@BotFather` команду `/setdomain` и привяжите ваш домен сервера (на `localhost` используйте `DEV_AUTH_BYPASS=true`, указав свой Telegram Chat ID в форме входа — алерты будут приходить в ваш Telegram, если бот стартовал диалог `/start`).
3. **Вариант без домена и HTTPS (вход по логину/паролю по IP):** можно жёстко задать пользователей в `.env`:
   ```env
   STATIC_USERS=alex:пароль1:123456789,partner:пароль2:987654321
   DEV_AUTH_BYPASS=false
   ```
   Тогда Telegram Login Widget не нужен, а каждый пользователь сразу привязан к своему Telegram ID для алертов.
4. Для полного входа через Telegram Login Widget (с доменом + HTTPS) пропишите в `.env`:
   ```env
   TELEGRAM_BOT_TOKEN=123456:ABC-DEF...
   TELEGRAM_BOT_USERNAME=your_spread_bot
   # Опционально ограничить доступ только своим Telegram ID:
   ALLOWED_TELEGRAM_IDS=123456789
   # На проде с доменом отключите dev-вход:
   DEV_AUTH_BYPASS=false
   ```

---

## Деплой на Linux VPS через Docker

```bash
cp .env.example .env
# отредактируйте .env (ALOR_REFRESH_TOKEN, TELEGRAM_BOT_TOKEN, SESSION_SECRET)
docker compose up -d --build
```
Приложение будет доступно на порту `8000` (backend сам раздаёт собранный `frontend/dist`). Рекомендуется поставить перед ним Caddy или Nginx с HTTPS, чтобы работал Telegram Login Widget.

cd /to/folder
git fetch origin
git reset --hard origin/main
docker compose up -d --build


cd /to/folder
git pull
docker compose up -d --build