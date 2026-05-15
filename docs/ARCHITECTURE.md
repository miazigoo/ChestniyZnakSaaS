# Marking Platform MVP

Рабочий MVP собран как модульный FastAPI backend с границами будущих сервисов:

- `auth`: пользователи, организации, membership, JWT, refresh tokens, device flow;
- `core`: partner links, products, packaging rules, production orders;
- `codes`: импорт пулов, дедупликация, резервирование, скачивание;
- `packaging`: тара, сканы, capacity, идемпотентность, вложенность;
- `exports`: CSV выгрузка связок `mark_code -> package_code`;
- `billing`: подписки заводов, платежи ЮKassa, webhook и повторные списания;
- `audit`: запись критичных действий в БД.

Такой старт сохраняет микросервисную дисциплину из ТЗ, но дает один реально запускаемый контур.
Позже модули можно вынести в отдельные контейнеры без изменения публичных API.

## Локальный запуск

```bash
make install
make run
```

Swagger UI: `http://localhost:8000/api/docs`.

Docker-контур:

```bash
docker compose up --build
```

Nginx будет доступен на `http://localhost:8080`.

## Качество

```bash
make format
make lint
make typecheck
make test
```

## Billing Flow

1. Завод вызывает `POST /api/v1/billing/checkout`.
2. Backend создает платеж ЮKassa на 8000 RUB с redirect confirmation и `save_payment_method`.
3. Клиент оплачивает счет в тестовой ЮKassa.
4. ЮKassa отправляет `POST /api/v1/billing/webhooks/yookassa`.
5. Backend переводит подписку в `active`, ставит `expires_at = now + 30 days`,
   сохраняет `payment_method_id` и включает `auto_renew`.
6. Плановое продление создает платеж через сохраненный `payment_method_id`.

Plant-операции по каталогу, заказам, кодам, упаковке и экспорту проходят через проверку
активной или trial-подписки. Поставщики не платят напрямую, но работают только в контуре
активной подписки завода.

Pre-commit:

```bash
make precommit
```
