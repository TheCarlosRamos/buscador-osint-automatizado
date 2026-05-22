SHELL := /bin/bash

COMPOSE ?= docker compose
FRONTEND_DIR := frontend
BACKEND_DIR := backend
WORKERS_DIR := workers
RAG_SERVICES_DIR := backend/rag_services
RAG_COMPOSE ?= $(COMPOSE) --project-directory $(RAG_SERVICES_DIR) -p buscador-rag -f $(RAG_SERVICES_DIR)/docker-compose.yml

.DEFAULT_GOAL := help

.PHONY: help check-tools setup-env setup install-frontend build up up-headed up-vault down restart reset \
	logs logs-backend logs-frontend ps status health smoke sync-db-roles seed-admin ollama-warmup test-user \
	test test-backend test-workers test-frontend test-e2e test-rag-llm lint lint-python lint-frontend format format-check

help: ## Mostra os comandos disponiveis
	@awk 'BEGIN {FS = ":.*##"; printf "\nBuscador OSINT - comandos locais\n\n"} /^[a-zA-Z0-9_.-]+:.*##/ {printf "  make %-22s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@printf "\nFluxo recomendado para teste de usuario:\n"
	@printf "  make setup\n"
	@printf "  make test-user\n\n"
	@printf "URLs principais:\n"
	@printf "  Frontend HTTP:  http://localhost:8080\n"
	@printf "  Frontend HTTPS: https://localhost:8443\n"
	@printf "  Backend API:    http://localhost:8000\n"
	@printf "  API docs:       http://localhost:8000/docs\n\n"

check-tools: ## Verifica Docker, Node/npm e Python
	@command -v docker >/dev/null || { echo "Docker nao encontrado. Instale/abra o Docker Desktop para Mac."; exit 1; }
	@$(COMPOSE) version >/dev/null || { echo "docker compose nao esta disponivel."; exit 1; }
	@command -v node >/dev/null || echo "Aviso: node nao encontrado; alvos locais do frontend podem falhar."
	@command -v npm >/dev/null || echo "Aviso: npm nao encontrado; alvos locais do frontend podem falhar."
	@command -v python3 >/dev/null || echo "Aviso: python3 nao encontrado; alvos locais de testes Python podem falhar."

setup-env: ## Cria .env local a partir dos exemplos, sem sobrescrever
	@test -f .env || cp .env.example .env
	@test -f $(FRONTEND_DIR)/.env || cp $(FRONTEND_DIR)/.env.example $(FRONTEND_DIR)/.env
	@test -f $(RAG_SERVICES_DIR)/.env || cp $(RAG_SERVICES_DIR)/.env.example $(RAG_SERVICES_DIR)/.env
	@if grep -qx 'AUTH_JWT_SECRET_KEY=change-me-dev-only' .env; then \
		tmpfile=$$(mktemp); \
		sed 's/^AUTH_JWT_SECRET_KEY=change-me-dev-only$$/AUTH_JWT_SECRET_KEY=change-me-dev-only-32-bytes-minimum/' .env > "$$tmpfile"; \
		mv "$$tmpfile" .env; \
		echo "AUTH_JWT_SECRET_KEY dev atualizado para tamanho minimo de 32 bytes."; \
	fi
	@for key in APP_DB_USER APP_DB_PASSWORD API_WORKER_PASSWORD AUTH_JWT_SECRET_KEY BOOTSTRAP_ADMIN_EMAIL BOOTSTRAP_ADMIN_PASSWORD; do \
		if ! grep -q "^$${key}=" .env 2>/dev/null; then \
			grep "^$${key}=" .env.example >> .env; \
			echo "Adicionado ao .env: $${key}"; \
		fi; \
	done
	@echo "Arquivos .env prontos."

setup: check-tools setup-env install-frontend ## Prepara ambiente local do mac
	@echo "Setup concluido. Use: make test-user"

install-frontend: ## Instala dependencias do frontend
	cd $(FRONTEND_DIR) && npm ci

build: setup-env ## Builda as imagens Docker do stack principal
	$(COMPOSE) build

up: setup-env ## Sobe o stack principal em background
	$(COMPOSE) up --build -d
	@$(COMPOSE) run --rm kafka-init
	@$(MAKE) --no-print-directory health

up-headed: setup-env ## Sobe tambem workers com Playwright/Chromium
	$(COMPOSE) --profile headed up --build -d
	@$(MAKE) --no-print-directory health

up-vault: setup-env ## Sobe o stack incluindo Vault dev
	$(COMPOSE) --profile vault up --build -d
	@$(MAKE) --no-print-directory health

down: ## Para os containers, preservando volumes
	$(COMPOSE) down
	$(RAG_COMPOSE) down

restart: down up ## Reinicia o stack principal

reset: ## Para tudo e remove volumes locais de banco/cache/storage
	$(COMPOSE) down -v --remove-orphans
	$(RAG_COMPOSE) down -v --remove-orphans

logs: ## Acompanha logs de todos os servicos
	$(COMPOSE) logs -f --tail=200

logs-backend: ## Acompanha logs do backend e workers
	$(COMPOSE) logs -f --tail=200 backend backend-worker backend-beat workers

logs-frontend: ## Acompanha logs do frontend
	$(COMPOSE) logs -f --tail=200 frontend

ps: status ## Alias para status

status: ## Lista containers e estado dos servicos
	$(COMPOSE) ps
	$(RAG_COMPOSE) ps

health: ## Aguarda backend e frontend responderem
	@printf "Aguardando backend em http://localhost:8000/health"
	@for i in {1..90}; do \
		if curl -fsS http://localhost:8000/health >/dev/null 2>&1; then \
			printf "\nBackend OK.\n"; \
			break; \
		fi; \
		printf "."; \
		sleep 2; \
		if [ "$$i" -eq 90 ]; then \
			printf "\nBackend nao respondeu a tempo. Veja: make logs-backend\n"; \
			exit 1; \
		fi; \
	done
	@printf "Aguardando frontend em http://localhost:8080"
	@for i in {1..60}; do \
		if curl -fsSI http://localhost:8080 >/dev/null 2>&1; then \
			printf "\nFrontend OK.\n"; \
			break; \
		fi; \
		printf "."; \
		sleep 2; \
		if [ "$$i" -eq 60 ]; then \
			printf "\nFrontend nao respondeu a tempo. Veja: make logs-frontend\n"; \
			exit 1; \
		fi; \
	done

smoke: ## Faz checagens HTTP rapidas no stack em execucao
	@curl -fsS http://localhost:8000/health >/dev/null
	@curl -fsSI http://localhost:8080 >/dev/null
	@$(COMPOSE) ps
	@echo "Smoke test OK."

sync-db-roles: ## Sincroniza senha e grants do papel api_worker (idempotente)
	$(COMPOSE) exec -T postgres bash /docker-entrypoint-initdb.d/01_init_roles.sh

seed-admin: sync-db-roles ## Garante o admin dev e redefine a senha conforme .env
	$(COMPOSE) exec -T -e BOOTSTRAP_ADMIN_RESET_PASSWORD=true backend python -m database.seed

test-user: setup-env ## Sobe tudo sem mocks, incluindo servicos RAG, e imprime URLs para teste manual de usuario
	$(RAG_COMPOSE) up -d
	VITE_USE_MOCK_API=false VITE_MOCK_API_DELAY_MS=0 $(COMPOSE) up --build -d
	@$(COMPOSE) run --rm kafka-init
	@$(MAKE) --no-print-directory health
	@$(MAKE) --no-print-directory seed-admin
	@$(MAKE) --no-print-directory smoke
	@printf "\nAmbiente pronto para teste de usuario.\n"
	@printf "  Modo mock: DESLIGADO (VITE_USE_MOCK_API=false)\n"
	@printf "  Frontend: https://localhost:8443 ou http://localhost:8080\n"
	@printf "  Backend:  http://localhost:8000\n"
	@printf "  Docs API: http://localhost:8000/docs\n"
	@printf "  RAG Qdrant: http://localhost:16333\n"
	@printf "  RAG Ollama: http://localhost:11434\n"
	@printf "  RAG SeaweedFS: http://localhost:18333\n"
	@printf "  Admin dev: admin@example.com / ChangeMeDev123!\n\n"
	@printf "Para acompanhar erros durante o teste: make logs\n"

test: test-backend test-workers test-frontend ## Roda testes automatizados principais

ollama-warmup: ## Aquece llama no container ollama (rede Docker; 1a chamada e lenta no Mac)
	@printf "Aquecendo http://ollama:11434 (1-3 min no Mac Docker)...\n"
	@$(COMPOSE) exec -T backend-worker curl -fsS --max-time 600 \
		-X POST http://ollama:11434/api/generate \
		-H 'Content-Type: application/json' \
		-d '{"model":"llama3.2:1b","prompt":"Diga ok.","stream":false,"options":{"num_predict":16}}' \
		| python3 -c "import json,sys; r=json.load(sys.stdin); print('Resposta:', (r.get('response') or '')[:80])"

test-rag-llm: ## Testes unitarios RAG/LLM + integracao Ollama (se disponivel)
	cd $(BACKEND_DIR) && uv run pytest \
		tests/rag/services/test_ollama_explainer.py \
		tests/rag/services/test_dossie_compiler.py \
		tests/unit/test_target_resolution.py \
		tests/rag/integration/test_dossie_llm_e2e.py -v --tb=short

test-rag-llm-flow: ## Health + seed Qdrant + resumo LLM na API (stack Docker rodando)
	@chmod +x scripts/test_rag_llm_flow.sh
	@./scripts/test_rag_llm_flow.sh

test-backend: ## Roda testes unitarios do backend
	cd $(BACKEND_DIR) && python3 -m pytest tests/unit/ -m unit --cov=src --cov-report=term-missing

test-workers: ## Roda testes unitarios dos workers
	cd $(WORKERS_DIR) && python3 -m pytest tests/unit/ -m unit --cov=workers --cov-report=term-missing

test-frontend: ## Roda testes unitarios do frontend
	cd $(FRONTEND_DIR) && npm run test:run

test-e2e: ## Roda testes e2e/visuais do frontend em modo mock
	cd $(FRONTEND_DIR) && npm run test:e2e

lint: lint-python lint-frontend ## Roda linters principais

lint-python: ## Roda Ruff nos pacotes Python
	python3 -m ruff check . --config documentation/secops/pyproject.toml

lint-frontend: ## Roda ESLint e type-check do frontend
	cd $(FRONTEND_DIR) && npm run lint && npm run type-check

format: ## Formata Python e frontend
	python3 -m ruff format . --config documentation/secops/pyproject.toml
	cd $(FRONTEND_DIR) && npm run format

format-check: ## Verifica formatacao Python e frontend
	python3 -m ruff format --check . --config documentation/secops/pyproject.toml
	cd $(FRONTEND_DIR) && npm run format:check
