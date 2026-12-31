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

.PHONY: test
test: ## Run the tests
	python3 .claude/hooks/test_guard.py

.PHONY: secrets
secrets: ## Scan the full Git history for secrets (needs Docker)
	scripts/scan-secrets.sh

.PHONY: check
check: lint test secrets ## Run everything CI runs
