# Buscador OSINT Automatizado

Sistema de buscas OSINT federadas para a PCDF (Polícia Civil do Distrito Federal), desenvolvido em parceria com a UnB no contexto da disciplina de Engenharia de Produto de Software (EPS 2026.1).

O sistema realiza buscas automáticas em fontes públicas, gera dossiês com hash SHA-256 (cadeia de custódia) e aplica controles de proteção de dados conforme a LGPD.

---

## Sumário

- [Sobre o Projeto](#sobre-o-projeto)
- [Arquitetura](#arquitetura)
- [Pré-requisitos](#pré-requisitos)
- [Como Executar](#como-executar)
- [Como Testar](#como-testar)
- [Qualidade de Código](#qualidade-de-código)
- [Documentação](#documentação)
- [Contribuindo](#contribuindo)

---

## Sobre o Projeto

O **Buscador OSINT Automatizado** é uma plataforma de inteligência de fontes abertas que:

- Realiza buscas federadas por CPF, nome ou outros identificadores em fontes públicas.
- Gera dossiês de evidências com integridade garantida por SHA-256 (CPP Art. 158-B).
- Mantém trilha de auditoria completa de todas as operações de busca.
- Aplica minimização de dados e políticas de retenção conforme a LGPD.
- Fornece RBAC (controle de acesso baseado em papéis) para operadores da PCDF.

**Curso:** EPS (FGA0316) — 2026.1 · **Organização:** FCTE-UNB-EPS5

---

## Arquitetura

| Camada | Tecnologia |
|--------|-----------|
| Frontend | React + TypeScript + Vite |
| API Gateway | Python 3.12 + FastAPI |
| Workers | Celery (scrapers modulares) |
| Fila / Cache | Redis |
| Banco de dados | PostgreSQL (metadados + auditoria) |
| Armazenamento de objetos | SeaweedFS / MinIO (dossiês + evidências) |
| Vector DB | Qdrant (RAG) |
| Mensageria | Kafka |
| Segredos | HashiCorp Vault |
| Proxy / LB | Nginx |

Diagramas detalhados:

- [Infraestrutura e Tech Stack](documentation/diagrams/Diagramas_Buscador_OSINT.md#diagrama-1-infraestrutura-tech-stack)
- [Arquitetura de Aplicação](documentation/diagrams/Diagramas_Buscador_OSINT.md#diagrama-2-arquitetura-da-aplicação)
- [Diagrama Entidade-Relacionamento](documentation/diagrams/Diagrama_Entidade_Relacionamento.png)
- [Arquitetura RAG](documentation/rag/RAG_ARCHITECTURE.md)

---

## Pré-requisitos

| Ferramenta | Versão mínima | Notas |
|-----------|--------------|-------|
| Docker Desktop | 24+ | Com Docker Compose v2 integrado |
| GNU Make | 3.81+ | `make --version` |
| Node.js | 20 LTS | Para dev local do frontend |
| Python | 3.12 | Para testes locais do backend |

> **Windows:** use WSL 2 ou Git Bash para os targets do `Makefile`.

---

## Como Executar

### Subida rápida (fluxo recomendado)

```bash
# 1. Clone o repositório
git clone https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1.git
cd buscador-osint-automatizado-eps_2026_1_grupo_1

# 2. Prepare o ambiente (cria .env, instala frontend, verifica ferramentas)
make setup

# 3. Sobe todos os serviços + seed do admin + smoke test
make test-user
```

Após a subida o sistema estará disponível em:

| Serviço | URL |
|---------|-----|
| Frontend (HTTP) | http://localhost:8080 |
| Frontend (HTTPS) | https://localhost:8443 |
| API REST | http://localhost:8000 |
| Documentação interativa (Swagger) | http://localhost:8000/docs |

Credenciais padrão de desenvolvimento: `admin@example.com` / `ChangeMeDev123!`

### Outros comandos úteis

```bash
make up           # Sobe o stack em background sem seed
make down         # Para os containers (preserva volumes)
make restart      # Para e sobe novamente
make reset        # Remove containers e volumes (banco zerado)
make logs         # Acompanha logs de todos os serviços
make logs-backend # Logs do backend + workers
make status       # Lista containers e status
make health       # Aguarda backend e frontend responderem
```

Para ver todos os comandos disponíveis:

```bash
make help
```

---

## Como Testar

### Todos os testes automatizados

```bash
make test
```

### Por camada

```bash
# Backend (unit — sem Docker necessário)
make test-backend

# Workers (unit — sem Docker necessário)
make test-workers

# Frontend (Vitest)
make test-frontend

# Frontend end-to-end (Playwright, modo mock)
make test-e2e

# RAG / LLM (requer variáveis OPENROUTER_API_KEY)
make test-rag-llm
```

### Diretamente com pytest (backend)

```bash
# Apenas unit tests
cd backend && python3 -m pytest tests/unit/ -m unit --cov=src --cov-report=term-missing

# Testes de integração (requer Redis: docker compose up redis -d)
cd backend && python3 -m pytest tests/integration/ -m integration --cov=src --cov-report=term-missing
```

Cobertura mínima exigida pela CI: **60%**.

---

## Qualidade de Código

### Pre-commit (gate local)

```bash
python3 -m pip install pre-commit
pre-commit install
pre-commit run --all-files
```

Os hooks executam: Ruff lint, Ruff format, Bandit, ESLint, TypeScript type-check e Vitest.

### Manualmente

```bash
# Lint + format Python
make lint-python
make format

# Lint + type-check Frontend
make lint-frontend

# Auto-fix tudo de uma vez
ruff check --fix . --config documentation/secops/pyproject.toml && \
ruff format . --config documentation/secops/pyproject.toml
```

### Pipeline de CI (GitHub Actions)

| Check | Arquivo | Bloqueante? |
|-------|---------|-------------|
| Ruff Lint & Format | `.github/workflows/ci-quality.yml` | Sim |
| Bandit Security Scan | idem | Sim |
| Safety Dependency Check | idem | Não |

---

## Documentação

| Documento | Descrição |
|-----------|-----------|
| [Diagramas de Arquitetura](documentation/diagrams/Diagramas_Buscador_OSINT.md) | Infraestrutura, aplicação e fluxo de desenvolvimento |
| [Modelagem do Banco de Dados](documentation/database/MODELAGEM_BANCO_DADOS.md) | Diagrama ER e modelo lógico |
| [Política de Governança de Storage](documentation/database/POLITICA_GOVERNANCA_STORAGE.md) | MinIO/SeaweedFS, retenção LGPD |
| [Backup e Restore](documentation/database/BACKUP_RESTORE.md) | Procedimentos de DR do banco |
| [Arquitetura RAG](documentation/rag/RAG_ARCHITECTURE.md) | Pipeline de busca vetorial e LLM |
| [SecOps — Relatório](documentation/secops/REPORT.md) | Resultados do hardening de segurança |
| [Dependabot](documentation/secops/dependabot.md) | Atualizações de versão/segurança de dependências e triagem |
| [SIEM Wazuh](documentation/siem/README.md) | Monitoramento e resposta a incidentes |
| [TAP — Termo de Abertura do Projeto](documentation/TAP_Termo_de_Abertura_do_Projeto.md) | Escopo, entregas e stakeholders |
| [Análise PRINCE2 / PMBOK](documentation/analysis/PRINCE2_e_PMBOK_Sintese.md) | Síntese dos processos de gestão adotados |
| [Integração SonarQube](sonarqube_integration.md) | Guia de configuração do SonarCloud |

---

## Contribuindo

Consulte o [CONTRIBUTING.md](CONTRIBUTING.md) para convenções de branch, commits, fluxo de PR e como resolver falhas de CI.
