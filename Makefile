.DEFAULT_GOAL := help

.PHONY: help
help: ## List the available commands
	@awk -F ':.*## ' '/^[a-z-]+:.*## / {printf "%-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

.PHONY: setup
setup: ## Install the Git hooks
	pre-commit install

.PHONY: lint
lint: ## Run every static check on every file
	pre-commit run --all-files

.PHONY: build
build: ## Build the container images
	docker build -t blood-customer-rag/api api

.PHONY: test
test: test-guard test-db test-api ## Run every test

.PHONY: test-guard
test-guard: ## Test the agent command guard
	python3 .claude/hooks/test_guard.py

.PHONY: test-db
test-db: ## Test the migrations and the isolation between customers
	cd tests && uv run --locked pytest db

.PHONY: test-api
test-api: build ## Check the Blood code, then test the API image
	docker build --target check api
	cd tests && uv run --locked pytest api

.PHONY: secrets
secrets: ## Scan the full Git history for secrets (needs Docker)
	scripts/scan-secrets.sh

.PHONY: check
check: lint test secrets ## Run everything CI runs
