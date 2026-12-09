.PHONY: run test lint migrate shell celery beat docker-up docker-down docker-build docker-restart docker-logs docker-shell makemigrations createsuperuser seed-data seed-data-reset format docker-prod-up docker-prod-build

# === Local Development (without Docker) ===
run:
	python manage.py runserver

celery:
	celery -A pulse worker -l info

beat:
	celery -A pulse beat -l info

format:
	ruff check --fix .
	black .
	isort .

# === Docker Lifecycle ===
docker-build:
	docker compose build

docker-up:
	docker compose up -d

docker-down:
	docker compose down

docker-restart:
	docker compose restart

docker-logs:
	docker compose logs -f

docker-shell:
	docker compose exec web bash

# === Docker-Wrapped Django Commands ===
migrate:
	docker compose exec web python manage.py migrate

makemigrations:
	docker compose exec web python manage.py makemigrations

createsuperuser:
	docker compose exec web python manage.py createsuperuser

seed-data:
	docker compose exec web python manage.py seed_data

seed-data-reset:
	docker compose exec web python manage.py seed_data --reset

shell:
	docker compose exec web python manage.py shell_plus

test:
	docker compose exec web pytest

lint:
	docker compose exec web ruff check .

# === Production ===
docker-prod-up:
	docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d

docker-prod-build:
	docker compose -f docker-compose.yml -f docker-compose.prod.yml build

# === Schema Management ===
schema-validate:
	docker compose exec web python manage.py spectacular --validate --fail-on-warn

schema-export:
	docker compose exec web python manage.py spectacular --file schema.yml
