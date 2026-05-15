.PHONY: install run test lint format typecheck precommit docker-up docker-down

install:
	.venv/bin/pip install -U pip
	.venv/bin/pip install -e ".[dev]"

run:
	.venv/bin/uvicorn marking_platform.main:app --reload --host 0.0.0.0 --port 8000

test:
	.venv/bin/pytest

lint:
	.venv/bin/black --check src tests
	.venv/bin/isort --check-only src tests
	.venv/bin/flake8 src tests

format:
	.venv/bin/black src tests
	.venv/bin/isort src tests

typecheck:
	.venv/bin/mypy src tests

precommit:
	.venv/bin/pre-commit run --all-files

docker-up:
	docker compose up --build

docker-down:
	docker compose down -v
