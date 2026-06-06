# Contribuindo para o Buscador OSINT Automatizado

Guia completo para contribuir com o projeto: branches, commits, PRs e resolução de falhas de CI.

---

## Sumário

1. [Pré-requisitos de Desenvolvimento](#1-pré-requisitos-de-desenvolvimento)
2. [Convenção de Branches](#2-convenção-de-branches)
3. [Padrão de Commits](#3-padrão-de-commits)
4. [Fluxo de Pull Request](#4-fluxo-de-pull-request)
5. [Pre-commit (Gate Local)](#5-pre-commit-gate-local)
6. [Pipeline de CI](#6-pipeline-de-ci)
7. [Auto-fix Rápido](#7-auto-fix-rápido)

---

## 1. Pré-requisitos de Desenvolvimento

Antes de começar, configure o ambiente local (veja o [README](README.md#pré-requisitos) para detalhes):

```bash
make setup
pre-commit install
```

---

## 2. Convenção de Branches

```
<type>/<short-description>
```

| Tipo | Quando usar | Exemplo |
|------|-------------|---------|
| `feat/` | Nova funcionalidade | `feat/cpf-search-endpoint` |
| `fix/` | Correção de bug | `fix/scraper-timeout-handling` |
| `chore/` | Manutenção, deps, tooling | `chore/upgrade-ruff-config` |
| `docs/` | Somente documentação | `docs/api-authentication-guide` |
| `ci/` | Mudanças no pipeline CI/CD | `ci/add-sonarcloud-step` |
| `refactor/` | Reestruturação sem mudança de comportamento | `refactor/extract-search-service` |

**Regras:**
- Lowercase com hífens (kebab-case)
- Menos de 50 caracteres no total
- Sempre ramifique a partir de `main`:

```bash
git checkout main && git pull origin main && git checkout -b feat/my-feature
```

---

## 3. Padrão de Commits

Este projeto segue o **Conventional Commits v1.0.0**.
Referência: https://www.conventionalcommits.org/en/v1.0.0/

### Formato

```
<type>[(scope)]: <description>

[optional body]

[optional footer(s)]
```

### Tipos

| Tipo | SemVer | Quando usar |
|------|--------|-------------|
| `feat` | MINOR | Nova funcionalidade visível ao usuário |
| `fix` | PATCH | Correção de bug |
| `docs` | — | Somente documentação |
| `chore` | — | Manutenção (deps, configs, tooling) |
| `ci` | — | Mudanças no pipeline CI/CD |
| `refactor` | — | Mudança de código sem corrigir nem adicionar |
| `perf` | PATCH | Melhoria de performance |
| `test` | — | Adição ou correção de testes |
| `build` | — | Sistema de build ou dependências externas |
| `style` | — | Formatação, espaço em branco (sem mudança de lógica) |

### Escopos

| Escopo | Cobre |
|--------|-------|
| `api` | Backend FastAPI — rotas, schemas, services |
| `frontend` | Frontend React/TypeScript |
| `workers` | Celery workers, scrapers, processamento de tarefas |
| `infra` | Docker, Docker Compose, Nginx, deploy |
| `docs` | Arquivos de documentação |
| `ci` | Workflows do GitHub Actions |

### Exemplos

```
feat(api): add CPF search endpoint with Pydantic validation

fix(workers): handle timeout in social media scraper gracefully

docs(api): document authentication flow and RBAC endpoints

chore(infra): upgrade PostgreSQL from 15 to 16 in docker-compose

ci: add SonarCloud analysis step to quality pipeline

refactor(api): extract evidence hashing into shared service

perf(workers): batch database inserts for scraper results

test(api): add integration tests for dossier generation

feat(api)!: change search response format to include pagination

BREAKING CHANGE: Search endpoint now returns paginated results.
The results field is wrapped in a data object with total, page,
and page_size fields.
```

### Regras

- Subject: modo imperativo, primeira letra minúscula, sem ponto final, máximo 72 caracteres.
- Body: explique o **porquê**, não o **o quê** (o diff já mostra o quê).
- Uma mudança lógica por commit.
- Referencie issues no footer: `Closes #42` ou `Refs #42`.

### Breaking Changes

Adicione `!` após type/scope: `feat(api)!: redesign search response schema`
Ou use um footer `BREAKING CHANGE:`.

---

## 4. Fluxo de Pull Request

### Fluxo completo

```
1. Branch    →  git checkout -b feat/my-feature
2. Code      →  (faça as mudanças)
3. Check     →  pre-commit run --all-files
4. Fix       →  ruff check --fix . --config documentation/secops/pyproject.toml
                ruff format . --config documentation/secops/pyproject.toml
5. Commit    →  git add <files> && git commit -m "feat(api): description"
6. Push      →  git push -u origin feat/my-feature
7. PR        →  gh pr create ...
8. CI        →  gh pr checks <number>
9. Review    →  endereça feedback, commita, push
10. Merge    →  reviewer faz merge após aprovação + CI verde
```

### Criando um PR via CLI

```bash
git push -u origin feat/my-feature

gh pr create --title "feat(api): add CPF search endpoint" --body "$(cat <<'EOF'
## Summary
- Add new `/api/v1/search/cpf` endpoint
- Validate CPF format using custom Pydantic validator
- Queue search task via Celery for async processing

## Changes
- `src/search/router.py` — new route handler
- `src/search/schemas.py` — CPF request/response models
- `src/search/service.py` — search orchestration logic

## Testing
- [ ] Unit tests pass
- [ ] Integration test for endpoint
- [ ] Manual test with sample data

## Security Considerations
- CPF is PII — validated but not logged in plain text
- Search requires authentication and inquiry number

Closes #42
EOF
)"
```

### Título do PR

Mesmo formato dos commits: `<type>[(scope)]: <short description>`

### Seções obrigatórias na descrição

1. **Summary** — 1-3 bullet points (o quê e por quê)
2. **Changes** — lista de arquivos alterados e o que foi feito
3. **Testing** — checklist de como as mudanças foram verificadas
4. **Security Considerations** — implicações de segurança (obrigatório neste projeto)
5. **Issue reference** — `Closes #N` ou `Refs #N`

### Requisitos para merge

- Ao menos **1 review de aprovação**
- Todos os **comentários de review resolvidos**
- Todos os **checks de CI passando** (Ruff, Bandit)
- Reviews stale descartados em novos pushes

---

## 5. Pre-commit (Gate Local)

A CI em PRs para `main` pode estar limitada por cota do GitHub Actions. Execute o gate local antes de cada commit:

```bash
# Instalar (uma vez)
python3 -m pip install pre-commit
pre-commit install

# Executar em todos os arquivos
pre-commit run --all-files
```

Os hooks executam: Ruff lint, Ruff format, Bandit, ProxyClient import gate (workers), testes unit do backend/workers, ESLint, TypeScript type-check e Vitest.

---

## 6. Pipeline de CI

Arquivo: `.github/workflows/ci-quality.yml`
Gatilhos: push para `main`, PRs direcionados a `main`

### Job 1: Ruff Lint & Format Check

```bash
ruff check . --config documentation/secops/pyproject.toml
ruff format --check . --config documentation/secops/pyproject.toml
```

**Exemplo de falha de lint:**
```
src/search/router.py:15:1: F401 `os` imported but unused
src/search/service.py:42:5: S105 Possible hardcoded password
```

**Como corrigir:**
```bash
ruff check --fix . --config documentation/secops/pyproject.toml
ruff format . --config documentation/secops/pyproject.toml
```

Alguns problemas não têm auto-fix (ex.: S105 hardcoded password) — requerem correção manual.

### Job 2: Bandit Security Scan

```bash
bandit -r src/ backend/src/ --severity-level medium --confidence-level medium
```

**Como corrigir:**
- Mova segredos para variáveis de ambiente ou Vault.
- Substitua `assert` por tratamento de erro apropriado.
- Substitua `eval()`/`exec()` por alternativas seguras.
- Use `subprocess.run([...], shell=False)`.
- Use `hashlib.sha256()` em vez de md5/sha1.

Bandit não tem auto-fix — todas as correções são manuais.

### Job 3: Safety Dependency Check

```bash
cd documentation/secops && safety scan
```

**Como corrigir:** atualize a dependência vulnerável em `pyproject.toml` e execute `poetry lock`.

Roda com `continue-on-error: true` (não bloqueante).

### Resumo dos checks

| Check | Nome no GitHub | Bloqueante? |
|-------|---------------|-------------|
| Ruff | `Ruff Lint & Format Check` | Sim |
| Bandit | `Bandit Security Scan` | Sim |
| Safety | `Safety Dependency Check` | Não |

---

## 7. Auto-fix Rápido

```bash
# Lint + format de uma vez
ruff check --fix . --config documentation/secops/pyproject.toml && \
ruff format . --config documentation/secops/pyproject.toml

# Verificação sem alterações (dry run)
ruff check . --config documentation/secops/pyproject.toml && \
ruff format --check . --config documentation/secops/pyproject.toml && \
bandit -r src/ backend/src/ --severity-level medium --confidence-level medium

# Via Makefile
make lint
make format
```
