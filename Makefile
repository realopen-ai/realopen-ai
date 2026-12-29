.DEFAULT_GOAL := all
COMPOSE			= docker compose
COMPOSE_DEV		= $(COMPOSE) -f docker-compose.yml -f docker-compose.dev.yml
COMPOSE_MON		= $(COMPOSE) -f docker-compose.yml -f docker-compose.monitoring.yml
export REALOPEN_UID ?= $(shell id -u)
export REALOPEN_GID ?= $(shell id -g)

# Default: auto-setup if needed, then dev environment with hot-reloading
.PHONY: all
all: dev

# ── First-time setup: detect hardware, install Ollama, pull model ──
# Auto-detects whether setup is needed by checking data/.setup-complete
.PHONY: setup
setup:
	@bash scripts/setup.sh

# ── Run hardware detection only (writes data/hardware.json) ──
.PHONY: detect-hardware
detect-hardware:
	@bash scripts/detect-hardware.sh

# ── Startup script (runs on container start) ──
.PHONY: startup
startup:
	@bash scripts/startup.sh

.PHONY: voice-install
voice-install:
	@cd backend && poetry run python ../scripts/install-voice-models.py

.PHONY: sandbox-install
sandbox-install:
	@cd backend && poetry install

.PHONY: sandbox-build
sandbox-build:
	@docker build -t realopenai-sandbox:latest sandbox

.PHONY: sandbox-build-browser
sandbox-build-browser:
	@docker build --build-arg INSTALL_BROWSER_TESTS=true -t realopenai-sandbox:latest sandbox

# ── Development mode (hot reload, debug ports exposed) ──
.PHONY: dev
dev: startup detect-hardware
	@echo "Starting RealOpen-AI in development mode..."
	@$(COMPOSE_DEV) up --build

# ── Development mode (detached) ──
.PHONY: dev-d
dev-d: startup detect-hardware
	@echo "Starting RealOpen-AI in development mode (detached)..."
	@$(COMPOSE_DEV) up --build -d
	@echo ""
	@echo "  Frontend:	http://localhost:5173"
	@echo "  Backend:	http://localhost:8000"
	@echo "  API Docs:	http://localhost:8000/docs"
	@echo ""

# ── Production mode ──
.PHONY: up
up: startup detect-hardware
	@echo "Starting RealOpen-AI in production mode..."
	@$(COMPOSE) up --build -d
	@echo ""
	@echo "  App:		http://localhost"
	@echo "  API Docs:	http://localhost/api/docs (proxied)"
	@echo ""

# ── Let other devices on the network open the Docker version, or not (default) ──
.PHONY: network network-on network-off
network:
	@python3 scripts/network_access.py status

network-on:
	@python3 scripts/network_access.py on

network-off:
	@python3 scripts/network_access.py off

# ── Stop all services ──
.PHONY: down
down:
	@bash scripts/startup.sh stop
	@$(COMPOSE_DEV) --profile search --profile tunnel down 2>/dev/null || $(COMPOSE) --profile search --profile tunnel down

# ── Stop monitoring stack only ──
.PHONY: down-mon
down-mon:
	@$(COMPOSE_MON) down 2>/dev/null || true

# ── Restart all services ──
.PHONY: re
re: down all

# ── Stop and remove volumes (full reset) ──
.PHONY: clean
clean:
	@echo "Removing all containers, volumes, and images..."
	@$(COMPOSE) --profile search --profile tunnel down -v --rmi local 2>/dev/null || true
	@$(COMPOSE_DEV) --profile search --profile tunnel down -v --rmi local 2>/dev/null || true

# ── Monitoring stack ──
.PHONY: monitor
monitor: startup detect-hardware
	@echo "Starting monitoring stack..."
	@$(COMPOSE_MON) up -d
	@echo ""
	@echo "  App:			http://localhost"
	@echo "  API Docs:		http://localhost/api/docs (proxied)"
	@echo "  Grafana:		http://localhost:3000"
	@echo "  Victoria Metrics:	http://localhost:8428"
	@echo ""

# ── Stop monitoring ──
.PHONY: monitor-down
monitor-down:
	@$(COMPOSE_MON) down

# ── Ngrok tunnel ──
.PHONY: tunnel tunnel-off
tunnel:
	@python3 scripts/tunnel.py on

tunnel-off:
	@python3 scripts/tunnel.py off

# ── View logs ──
.PHONY: logs
logs:
	@$(COMPOSE) logs -f

# ── View backend logs ──
.PHONY: logs-backend
logs-backend:
	@$(COMPOSE) logs -f backend

# ── Shell into backend container ──
.PHONY: shell-backend
shell-backend:
	@docker exec -it realopen-backend bash

# ── Shell into PostgreSQL ──
.PHONY: shell-db
shell-db:
	@docker exec -it realopen-postgres psql -U realopen -d realopen

# ── Save chats, documents and settings in backups/, or bring them back ──
.PHONY: backup restore
backup:
	@python3 scripts/backup.py create

restore:
	@test -n "$(FILE)" || { echo "Usage: make restore FILE=backups/realopen-….tar.gz"; exit 1; }
	@python3 scripts/backup.py restore "$(FILE)"

# ── Run Alembic migration ──
.PHONY: migrate
migrate:
	@docker exec realopen-backend alembic upgrade head

# ── Create new Alembic migration ──
.PHONY: migration
migration:
	@read -p "Migration message: " msg; \
	docker exec realopen-backend alembic revision --autogenerate -m "$$msg"

# ── Health check ──
.PHONY: health
health:
	@bash scripts/health-check.sh

# ── Install frontend dependencies ──
.PHONY: npm-install
npm-install:
	@cd frontend && npm install && npm audit fix

# ── Pull ALL models for the current hardware profile ──
.PHONY: pull-models
pull-models:
	@echo "Pulling all models for current profile..."
	@bash -c 'PROFILE=$$(grep "^HARDWARE_PROFILE=" .env 2>/dev/null | cut -d= -f2 || echo cpu_small); \
		python3 scripts/profile-helper.py $$PROFILE all-models | while read model; do \
			echo "Pulling $$model..."; ollama pull $$model; \
		done'

# ── Validate profiles.yml ──
.PHONY: validate-profiles
validate-profiles:
	@python3 scripts/profile-helper.py cpu_small validate

# ── Validate modules.yml ──
.PHONY: validate-modules
validate-modules:
	@python3 scripts/profile-helper.py modules cpu_small validate-modules

# ── List available modules ──
.PHONY: list-modules
list-modules:
	@python3 scripts/profile-helper.py modules cpu_small list

# ── Pull models for optional modules ──
.PHONY: pull-module-models
pull-module-models:
	@echo "Pulling optional module models for current profile..."
	@bash -c 'PROFILE=$$(grep "^HARDWARE_PROFILE=" .env 2>/dev/null | cut -d= -f2 || echo cpu_small); \
		python3 scripts/profile-helper.py modules $$PROFILE all-module-models | while read model; do \
			echo "Pulling $$model..."; ollama pull $$model; \
		done'

# ── Reset setup (delete marker to re-run setup wizard on next start) ──
.PHONY: reset-setup
reset-setup:
	@rm -f data/.setup-complete
	@echo "Setup marker removed. Run 'make setup' or restart the app to go through setup again."

# ── Tests (local dependencies required; no running Ollama needed) ──
# Install with: cd backend && poetry install --with dev
#               cd frontend && npm ci
# Optional filters: make test-backend PYTEST_ARGS='tests/test_core_metrics.py'
PYTEST_ARGS ?=
COVERAGE_MIN ?= 80

.PHONY: test-backend test-frontend test coverage
test-backend:
	cd backend && poetry run pytest -q $(PYTEST_ARGS)

test-frontend:
	cd frontend && npm test

test: test-backend test-frontend

# Backend coverage gate, matching CI; frontend currently has no coverage gate.
coverage:
	cd backend && poetry run pytest -q --cov=app --cov-report=term-missing --cov-fail-under=$(COVERAGE_MIN) $(PYTEST_ARGS)

# Agent benchmarks need a running Ollama with the model installed.
# Optional filters: make benchmark BENCHMARK_ARGS='--case greeting --repeat 1'
.PHONY: benchmark
benchmark:
	cd backend && poetry run python -m benchmarks run $(BENCHMARK_ARGS)

.PHONY: native native-dev native-setup native-stop migrate-storage migrate-native
native:
	@bash scripts/start-native.sh

native-dev:
	@bash scripts/start-native.sh --dev

native-setup:
	@bash scripts/start-native.sh setup

native-stop:
	@python3 scripts/run-native.py stop

# The native version in a window of its own (macOS): desktop/dist/RealOpen-AI.app
.PHONY: desktop
desktop:
	cd desktop && npm ci --no-fund --no-audit && npm run build

migrate-storage:
	@python3 scripts/migrate-storage.py

migrate-native:
	@bash scripts/start-native.sh migrate

# Static architecture checks need only Python, without application dependencies.
.PHONY: check-architecture
check-architecture:
	python3 scripts/check-architecture.py
