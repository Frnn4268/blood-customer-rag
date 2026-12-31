.DEFAULT_GOAL := help

# Used when it exists. Nothing here reads it except the agent service.
export ANTHROPIC_API_KEY_FILE ?= $(wildcard secrets/anthropic_api_key)

.PHONY: help
help: ## List the available commands
	@awk -F ':.*## ' '/^[a-z-]+:.*## / {printf "%-15s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

.PHONY: setup
setup: ## Install the Git hooks
	pre-commit install

.PHONY: lint
lint: ## Run every static check on every file
	pre-commit run --all-files

.PHONY: build
build: ## Build the container images
	docker build -t blood-customer-rag/api api
	docker compose build agents ingest

.PHONY: up
up: ## Start the local environment at https://localhost:8443
	scripts/local-credentials.sh
	docker compose up -d --build --wait

.PHONY: observe
observe: ## Start it together with dashboards at http://localhost:3000
	scripts/local-credentials.sh
	docker compose -f compose.yaml -f compose.observability.yaml up -d --build --wait

.PHONY: reports
reports: ## Start it together with Metabase at http://localhost:3001
	scripts/local-credentials.sh
	docker compose -f compose.yaml -f compose.reports.yaml up -d --build --wait
	scripts/setup-metabase.py http://localhost:3001 .local/credentials

.PHONY: data
data: ## Load the policies and the sales dataset into the local environment
	docker compose run --rm --build ingest

.PHONY: assets
assets: ## Copy the models and test questions out of the image definition
	docker build --target test-assets --output type=local,dest=.local/assets agents

.PHONY: down
down: ## Stop the local environment and keep its data
	docker compose -f compose.yaml -f compose.observability.yaml -f compose.reports.yaml down

.PHONY: test
test: test-guard test-policy test-alerts test-db test-knowledge test-agents test-api test-edge test-telemetry test-reports test-chart test-cluster test-scan test-infrastructure ## Run every test

.PHONY: test-guard
test-guard: ## Test the agent command guard
	python3 .claude/hooks/test_guard.py

.PHONY: test-policy
test-policy: ## Test the permission policy
	docker compose run --rm --no-deps --entrypoint /opa policy check --strict /policies
	docker compose run --rm --no-deps --entrypoint /opa policy test /policies

.PHONY: test-db
test-db: ## Test the migrations and the isolation between customers
	cd tests && uv run --locked pytest db

.PHONY: test-knowledge
test-knowledge: assets ## Test documents, data loading and search quality
	cd tests && uv run --locked pytest knowledge

.PHONY: test-agents
test-agents: ## Test the agents against a stand-in for Claude
	cd tests && uv run --locked pytest agents

.PHONY: test-api
test-api: ## Check the Blood code, then test the API image
	docker build --target check api
	docker build -t blood-customer-rag/api api
	cd tests && uv run --locked pytest api

.PHONY: test-edge
test-edge: ## Test permissions and attacks through the whole environment
	docker compose build api agents
	cd tests && uv run --locked pytest edge

.PHONY: verify-live
verify-live: assets ## Measure the answers of real Claude. Costs money and needs a key
	cd tests && uv run --locked python -m live.run

.PHONY: test-telemetry
test-telemetry: ## Follow one question through traces, logs, metrics and dashboards
	docker compose build api agents
	cd tests && uv run --locked pytest telemetry

.PHONY: test-reports
test-reports: ## Check what Metabase shows, and what it cannot reach
	docker compose build api agents
	cd tests && uv run --locked pytest reports

.PHONY: test-alerts
test-alerts: ## Test that alerts sound when they should
	docker compose -f compose.yaml -f compose.observability.yaml run --rm --no-deps --entrypoint promtool \
		--workdir /etc/prometheus prometheus test rules alerts_test.yaml

.PHONY: test-chart
test-chart: ## Check the Helm chart and what it renders
	scripts/check-chart.sh

.PHONY: test-cluster
test-cluster: ## Install the chart in a disposable local cluster
	docker compose build api agents
	docker compose --profile data build ingest
	cd tests && uv run --locked pytest cluster

.PHONY: test-scan
test-scan: ## Attack the API with OWASP ZAP, and load it with k6
	docker compose build api agents
	cd tests && uv run --locked pytest scan

.PHONY: test-infrastructure
test-infrastructure: ## Check the Terraform files, without an AWS account
	scripts/check-infrastructure.sh

.PHONY: secrets
secrets: ## Scan the full Git history for secrets (needs Docker)
	scripts/scan-secrets.sh

.PHONY: check
check: lint test secrets ## Run everything CI runs
