# Wazuh Worker Agent Testing Guide

Este diretório contém documentação e guias para testar a implementação de agentes Wazuh em workers Celery (issue #97, Epic 7 - SIEM/Wazuh).

## 📋 Conteúdo

### 1. **[QUICK_REFERENCE.txt](./QUICK_REFERENCE.txt)** — Cartão Rápido
Referência rápida de uma página com comandos essenciais, portas, e troubleshooting. **Comece aqui se está com pressa.**

### 2. **[TESTING_GUIDE.md](./TESTING_GUIDE.md)** — Guia Completo de 9 Partes
Guia passo-a-passo abrangente para testar:
- Pré-requisitos e setup
- Verificação de imagens Docker
- Inicialização de containers
- Verificação de enrollment dos agentes
- Validação de regras Wazuh
- Testes de eventos sintéticos
- Verificação de logs
- Troubleshooting
- Cleanup

### 3. **[FINAL_SUMMARY.md](./FINAL_SUMMARY.md)** — Resumo da Implementação
Visão geral técnica da implementação de agentes em workers, incluindo:
- Arquitetura e design
- Arquivos criados/modificados
- Descobertas técnicas
- Validações realizadas
- Padrões e convenções

## 🚀 Quick Start

```bash
# 1. Copie o arquivo de exemplo de ambiente
cp .env.example .env.local

# 2. Configure o transporte SIEM (noop = desabilitado por padrão)
export SIEM_TRANSPORT=grpc

# 3. Inicie os containers
docker compose --profile siem up -d

# 4. Execute o teste automatizado
bash infra/wazuh/tests/test_worker_agents.sh

# 5. Verifique os resultados
# Exit code 0 = sucesso, 1 = falha
```

## 📁 Estrutura do Projeto

```
infra/wazuh/
├── tests/
│   ├── test_worker_agents.sh       ← Script de teste automatizado
│   └── README.md                   ← Este arquivo
├── rules/
│   └── osint_rules.xml             ← Rules 100001-100008
├── setup/
│   └── wazuh-setup.sh              ← Setup do Wazuh
└── config/
    └── ...                         ← Configs do Wazuh

backend/
├── Dockerfile                      ← Backend agent (issue #30)
├── Dockerfile.worker               ← Workers agents (issue #97) ✨
├── entrypoint.sh                   ← Backend entrypoint
└── entrypoint.worker.sh            ← Worker entrypoint ✨

docker-compose.yml                  ← Configuração de workers ✨
```

## 🔍 O que foi implementado (Issue #97)

| Componente | Status | Descrição |
|-----------|--------|-----------|
| `Dockerfile.worker` | ✅ | Worker container com Wazuh agent 4.9.2-1 |
| `entrypoint.worker.sh` | ✅ | Entrypoint com startup condicional de agentes |
| `docker-compose.yml` - workers | ✅ | 2 replicas: `web_crawler_worker_1`, `web_crawler_worker_2` |
| `.env.example` - worker vars | ✅ | `WAZUH_AGENT_NAME_WORKER_1`, `WAZUH_AGENT_NAME_WORKER_2` |
| Wazuh Rules 100003, 100007, 100008 | ✅ | Worker startup, task failures, unauthorized access |
| Documentação atualizada | ✅ | `agent-deployment.md`, `custom-rules.md` |
| Test harness | ✅ | `test_worker_agents.sh` para validação E2E |

## 📊 Nomes de Agentes

Cada worker tem um nome único para evitar colisões de enrollment:

- **Worker 1:** `worker-1` (variável: `WAZUH_AGENT_NAME_WORKER_1`)
- **Worker 2:** `worker-2` (variável: `WAZUH_AGENT_NAME_WORKER_2`)
- **Backend:** `backend-agent` (variável: `WAZUH_AGENT_NAME`)

## 🔌 Portas e Endpoints

| Serviço | Porta | Protocolo | Uso |
|---------|-------|-----------|-----|
| Wazuh Manager Events | 1514 | UDP | Envio de eventos dos agentes |
| Wazuh Manager Enrollment | 1515 | TCP | Enrollment e sincronização |
| Wazuh API | 55000 | TCP | Gerenciamento de agentes |
| Wazuh Dashboard | 5601 | TCP | Interface web (localhost:5601) |

## 🛠️ Troubleshooting Rápido

**Agentes não enrolam:**
```bash
docker compose logs -f wazuh
docker compose logs -f web_crawler_worker_1
```

**Regras não carregam:**
```bash
curl -s http://localhost:55000/api/rules?limit=1000 | jq '.data.items[] | select(.id == 100003 or .id >= 100007)'
```

**Verificar eventos:**
```bash
docker compose exec wazuh bash -c "tail -f /var/ossec/logs/alerts/alerts.json | jq ."
```

## 📖 Documentação Relacionada

- **[agent-deployment.md](../agent-deployment.md)** — Arquitetura completa de agentes (backend + workers)
- **[custom-rules.md](../custom-rules.md)** — Definição completa de rules (100001-100008)
- **[sonarqube_integration.md](../../sonarqube_integration.md)** — SonarCloud setup

## 🧪 Próximos Passos (Fora de Escopo #97)

As seguintes melhorias podem ser implementadas em futuros PRs:

- **Rule 100009:** Anomalias de profundidade de fila Celery
- **Rule 100010:** Detecção de rate limiting em scrapers
- **Rule 100011:** Acesso não autorizado a PostgreSQL (pgaudit)
- **Rule 100012:** Anomalias em acesso a secrets do Vault
- **Escalamento:** Suporte para mais de 2 workers com mesmo padrão

## ❓ Dúvidas?

1. Consulte **QUICK_REFERENCE.txt** para comandos comuns
2. Leia **TESTING_GUIDE.md** para procedimento passo-a-passo
3. Verifique **FINAL_SUMMARY.md** para detalhes técnicos
4. Abra uma issue no GitHub se encontrar problemas

---

**Issue:** #97 — Wazuh Agents on Celery Workers  
**Epic:** 7 — SIEM/Wazuh Integration  
**Status:** ✅ Implementado e Validado
