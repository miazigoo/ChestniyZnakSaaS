# OpenAPI

FastAPI генерирует актуальный контракт из кода:

- JSON: `/api/v1/openapi.json`
- Swagger UI: `/api/docs`
- ReDoc: `/api/redoc`

Черновики из исходных `.md` перенесены в реализованные группы endpoint'ов:

- `/api/v1/auth/*`
- `/api/v1/billing/*`
- `/api/v1/partners/*`
- `/api/v1/products`
- `/api/v1/packaging-rules`
- `/api/v1/orders/*`
- `/api/v1/code-pools/import`
- `/api/v1/package-units/*`
- `/api/v1/orders/{order_id}/exports`
