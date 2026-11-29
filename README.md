# MobiBank — мобильное банковское приложение (FastAPI)

Пример проекта по ТЗ: **FastAPI + SQLAlchemy + SQLite/PostgreSQL + JWT**, три файла бэкенда и 12 экранов фронтенда. Открытый API-документация доступна на `/docs`.

## Структура

```
mobile_bank/
├── database.py      # engine, SessionLocal, Base, get_db
├── schemas.py       # Pydantic-схемы запросов/ответов
├── main.py          # модели БД, JWT, все роуты API и HTML-страниц
├── templates/       # 12 экранов + base.html
├── static/          # app.css, app.js (frontend работает через API + JWT)
├── requirements.txt
├── run.sh
└── bank.db          # создаётся при первом запуске (в .gitignore)
```

## Запуск

```bash
cd ~/hello/mobile_bank
./run.sh
```

Откройте http://127.0.0.1:8000 — либо `/login` для входа, либо `/docs` для Swagger UI. Порт меняется переменной `PORT`: `PORT=8001 ./run.sh`.

## Деплой на Render

Репозиторий: https://github.com/form1t/mobibank

1. В [Render Dashboard](https://dashboard.render.com) выберите **New → Blueprint** и подключите репозиторий `form1t/mobibank`.
2. Render прочитает `render.yaml`: создаст бесплатный Web Service с командами
   `pip install -r requirements.txt` и `uvicorn main:app --host 0.0.0.0 --port $PORT`,
   а также сгенерирует секрет `SECRET_KEY`.
3. После деплоя откройте адрес сервиса (виден в дашборде, например `https://mobibank.onrender.com`):
   `/login` для входа и `/docs` для Swagger UI. Демо-пользователь создаётся автоматически.

Если создаёте обычный **Web Service** вместо Blueprint, задайте те же Build/Start commands вручную и обязательно добавьте Environment Variable `SECRET_KEY` (любая длинная случайная строка).

**Важно:** бесплатный план Render использует временную файловую систему, поэтому `bank.db` (SQLite) очищается при каждом рестарте или редеплое — зарегистрированные пользователи и операции не сохраняются. Для постоянного хранения данных создайте Render Postgres, добавьте `psycopg2-binary` в `requirements.txt` и задайте `DATABASE_URL` в Environment; код уже поддерживает PostgreSQL. Бесплатные сервисы также засыпают после периода неактивности, первый запрос после пробуждения может занять несколько десятков секунд.

При первом запуске создаётся демо-пользователь со счётом на 150 000 ₽:

| Email | Пароль |
|---|---|
| `demo@mobibank.ru` | `Demo12345` |

На странице входа есть кнопка «Войти как демо-пользователь». Новые пользователи при регистрации автоматически получают пустой счёт RUB.

## API

Все денежные суммы в API — десятичные числа с двумя знаками. В базе они хранятся **целым числом копеек** (`balance_cents`, `amount_cents`, `remaining_cents`), чтобы избежать ошибок округления `float`.

| Метод |Endpoint| Авторизация | Описание |
|---|---|---|---|
| POST | `/auth/register` | ❌ | Регистрация |
| POST | `/auth/login` | ❌ | Вход, выдача JWT |
| GET | `/users/me` | ✅ | Профиль пользователя |
| POST | `/accounts` | ✅ | Создать счёт |
| GET | `/accounts` | ✅ | Список счетов |
| GET | `/accounts/{id}` | ✅ | Инфо о счёте |
| POST | `/accounts/deposit` | ✅ | Пополнение |
| POST | `/accounts/withdraw` | ✅ | Снятие (проверка баланса) |
| POST | `/accounts/transfer` | ✅ | Перевод по номеру счёта |
| GET | `/transactions` | ✅ | История с фильтрами `type`, `date_from`, `date_to`, `min_amount`, `max_amount`, `limit`, `offset` |
| GET | `/transactions/{account_id}` | ✅ | История по счёту |
| POST | `/credits` | ✅ | Заявка на кредит |
| GET | `/credits` | ✅ | Список кредитов |
| GET | `/credits/{id}` | ✅ | Кредит и график платежей |
| POST | `/credits/{id}/repay` | ✅ | Погашение полностью или частично |

Пример вызова защищённого роута:

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@mobibank.ru","password":"Demo12345"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')

curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/accounts
```

Все изменения баланса за одну операцию происходят в одной транзакции БД; при снятии и переводе проверяется достаточность средств. Для PostgreSQL блокировка строки счёта делается через `SELECT ... FOR UPDATE` (в SQLite её нет, но записи сериализуются).

## Бизнес-логика

- **Пароли** — bcrypt (через SHA-256 дайджест, чтобы не зависеть от лимита 72 байта).
- **JWT** — HS256, `sub = user id`, срок по умолчанию 60 минут. Фронтенд хранит токен в `localStorage` и отправляет его в заголовке `Authorization: Bearer ...`.
- **Кредит** — аннуитетный платёж `P·i / (1 − (1+i)^−n)`, где `i = ставка / 12 / 100`. Ставки по срокам: 3 мес. — 12%, 6 — 13.5%, 12 — 15%, 24 — 17%, 36 — 18.5%, 60 — 21% годовых. При оформлении сумма зачисляется на счёт и фиксируется в `Transaction`; при погашении списывается со счёта и уменьшает остаток.
- **История** — каждая операция (`deposit`, `withdraw`, `transfer`, выдача и погашение кредита) попадает в таблицу `transactions`.

## Фронтенд (12 экранов)

| Экран | URL | Что делает |
|---|---|---|
| Login | `/login` | Email, пароль, глазик пароля, демо-вход |
| Register | `/register` | ФИО, email, телефон, пароль и подтверждение |
| Dashboard | `/app/dashboard` | Общий баланс, счета, быстрые действия, последние операции |
| Accounts | `/app/accounts` | Список счетов, детали, открытие нового |
| Deposit | `/app/deposit` | Выбор счёта, сумма, подтверждение |
| Withdraw | `/app/withdraw` | Выбор счёта, сумма, подтверждение |
| Transfer | `/app/transfer` | Счёт списания, номер получателя, сумма, комментарий |
| History | `/app/history` | Фильтры по типу, датам и сумме |
| Credits | `/app/credits` | Список кредитов, статус, остаток |
| CreditApply | `/app/credits/apply` | Сумма, срок, расчёт платежа |
| CreditDetail | `/app/credits/{id}` | График платежей, остаток, погашение |
| Profile | `/app/profile` | Данные пользователя, выход |

Если токена нет, защищённые страницы перенаправляют на `/login`; при ответе `401` токен удаляется.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./bank.db` | Строка подключения (можно PostgreSQL) |
| `SECRET_KEY` | файл `.secret_key` | Секрет подписи JWT |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Время жизни токена |
| `PORT` | `8000` | Порт в `run.sh` |

## Замечания по безопасности

- Защита от CSRF не нужна: авторизация идёт через заголовок, а не через cookie.
- Токен в `localStorage` уязвим к XSS — в реальном приложении лучше HttpOnly-cookie с CSRF-токеном или короткоживущий access token + refresh token.
- Ограничение частоты запросов и HTTPS/HSTS в этом учебном примере не реализованы — их ставит reverse proxy (nginx, Cloudflare) или код تشغيلной инфраструктуры.
- Для продакшена обязательно задайте `SECRET_KEY` и `DATABASE_URL` с PostgreSQL.
