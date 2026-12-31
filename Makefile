.DEFAULT_GOAL := help
COMPOSE := docker compose

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

up: ## Start the whole stack
	$(COMPOSE) up -d
	@echo "api      http://localhost:8080"
	@echo "docs     http://localhost:8080/docs"
	@echo "mailpit  http://localhost:8025"

down: ## Stop everything
	$(COMPOSE) down

reset: ## Stop and delete the database volume
	$(COMPOSE) down -v

logs: ## Tail the api logs
	$(COMPOSE) logs -f api

sh: ## Shell inside the api container
	$(COMPOSE) run --rm api bash

test: ## Run the test suite
	$(COMPOSE) run --rm api pytest -q

test-v: ## Run the test suite, verbose
	$(COMPOSE) run --rm api pytest -vv

lint: ## Lint
	$(COMPOSE) run --rm --no-deps api ruff check .

fmt: ## Format
	$(COMPOSE) run --rm --no-deps api ruff format .

migrate: ## Apply migrations
	$(COMPOSE) run --rm api alembic upgrade head

revision: ## Autogenerate a migration: make revision m="add tasks"
	$(COMPOSE) run --rm api alembic revision --autogenerate -m "$(m)"

downgrade: ## Roll back one migration
	$(COMPOSE) run --rm api alembic downgrade -1

check: ## Everything CI runs — do this before pushing
	$(COMPOSE) run --rm --no-deps api ruff check .
	$(COMPOSE) run --rm --no-deps api ruff format --check .
	$(COMPOSE) run --rm api pytest -q

seed: ## Seed editorial groups, shop items and legal docs (idempotent)
	$(COMPOSE) run --rm api python -m app.seeds

db: ## Browse the local database in a browser
	$(COMPOSE) --profile tools up -d pgweb
	@echo "http://localhost:8081"

db-stop: ## Stop the database browser
	$(COMPOSE) --profile tools stop pgweb

psql: ## Open a psql shell
	$(COMPOSE) exec postgres psql -U achivy -d achivy

bench: ## Time the image pipeline
	$(COMPOSE) run --rm api python scripts/bench_images.py

emails: ## Send one of each email into Mailpit to look at
	$(COMPOSE) run --rm api python scripts/preview_emails.py
	@echo 'open http://localhost:8025'

ws-check: ## Manual realtime check (starts the api with WS_ENABLED=true)
	WS_ENABLED=true $(COMPOSE) up -d --force-recreate api
	@sleep 6
	$(COMPOSE) run --rm api python scripts/ws_check.py

secret: ## Push .env.production to Secret Manager AND force a new revision
	@gcloud secrets versions add achivy-env --data-file=.env.production --quiet
	@for v in $$(gcloud secrets versions list achivy-env --filter="state:enabled" \
	   --format="value(name)" --sort-by=~name | tail -n +2); do \
	   gcloud secrets versions disable $$v --secret=achivy-env --quiet; done
	@gcloud run services update achivy-api --region=us-central1 \
	   --update-labels="secret-rev=$$(date +%s)" --quiet >/dev/null
	@echo "secret published and a new revision is serving it"

deploy: ## Deploy to Cloud Run (needs gcloud auth)
	./scripts/deploy.sh

prod-smoke: ## Run the end-to-end check against the deployed service
	$(COMPOSE) run --rm --no-deps -e SMOKE_EMAIL -e SMOKE_PASSWORD api python scripts/prod_smoke.py

smoke: ## Curl the health endpoint
	@curl -s -w '\nHTTP %{http_code} in %{time_total}s\n' http://localhost:8080/health

.PHONY: help up down reset logs sh test test-v lint fmt migrate revision downgrade db db-stop seed check bench prod-smoke emails ws-check secret deploy psql smoke
