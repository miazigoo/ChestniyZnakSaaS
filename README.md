# Marking Platform

B2B SaaS MVP для управления кодами маркировки, заказами поставщиков, упаковкой в тару
и экспортом связок `код маркировки -> код тары`.

## Быстрый старт

```bash
make install
make run
```

Откройте `http://localhost:8000/api/docs`.

## Основной сценарий

1. Зарегистрировать завод через `POST /api/v1/auth/register-plant`.
2. Завод открывает тестовую оплату подписки через `POST /api/v1/billing/checkout`.
3. ЮKassa присылает webhook `payment.succeeded`, backend активирует подписку на 30 дней.
4. Зарегистрировать поставщика через `POST /api/v1/auth/register-supplier`.
5. Завод приглашает поставщика и поставщик принимает связь.
6. Завод создает изделие, правило упаковки и заказ.
7. Завод импортирует коды и резервирует их под заказ.
8. Поставщик скачивает коды, открывает тару и сканирует коды.
9. Завод генерирует экспорт `mark_code;package_code`.

## Подписки и ЮKassa

Тестовая подписка: `starter_monthly`, 8000 RUB за 30 дней.

Переменные окружения:

```bash
YOOKASSA_SHOP_ID=<test-shop-id>
YOOKASSA_SECRET_KEY=<test-secret-key>
PUBLIC_APP_URL=http://localhost:8000
SUBSCRIPTION_MONTHLY_PRICE_RUB=8000
SUBSCRIPTION_PERIOD_DAYS=30
```

Первый платеж создается с сохранением способа оплаты. После успешного webhook backend
сохраняет `payment_method_id`, включает `auto_renew` и может создавать последующие списания
через `POST /api/v1/billing/subscription/{plant_id}/renew`.

## Команды качества

```bash
make format
make lint
make typecheck
make test
```
