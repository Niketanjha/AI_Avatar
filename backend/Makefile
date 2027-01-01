.PHONY: check lint type test test-integration up down migrate

check: lint type test

lint:
	uv run ruff check app tests

type:
	uv run mypy app

test:
	uv run pytest --cov=app --cov-report=term-missing

test-integration:
	uv run pytest -m integration

up:
	docker compose up -d --build

down:
	docker compose down

migrate:
	uv run alembic upgrade head
