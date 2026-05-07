# Wazuh Worker Agent Testing Guide — Complete 9-Part Procedure

Este é o guia completo passo-a-passo para testar a implementação de agentes Wazuh em workers Celery.

## Visão Geral

A implementação adiciona agentes Wazuh a 2 workers Celery (`web_crawler_worker_1`, `web_crawler_worker_2`) para monitorar:
- Startup de workers (Rule 100007)
- Falhas de tarefas Celery (Rule 100008)
- Acesso de rede não autorizado (Rule 100003)

Além disso, mantém compatibilidade com o agente backend existente (issue #30).

---

## Part 1: Pré-requisitos e Setup

### Sistema Operacional
- macOS, Linux, ou WSL2 (Docker Desktop funciona em todos)
- Acesso a `docker`, `docker compose`, `bash`

### Verificar instalações
```bash
# Docker
docker --version
# Esperado: Docker version 24.0+

# Docker Compose
docker compose --version
# Esperado: Docker Compose version 2.20+

# Bash
bash --version
# Esperado: GNU bash version 5.0+
```

### Variáveis de ambiente
```bash
# Copie o arquivo de exemplo
cp .env.example .env.local

# Configure o transporte SIEM
# Opções: noop (desabilitado), grpc (ativado)
export SIEM_TRANSPORT=grpc

# Você pode adicionar ao seu shell profile para persistir:
# echo "export SIEM_TRANSPORT=grpc" >> ~/.bashrc  # Linux
# echo "export SIEM_TRANSPORT=grpc" >> ~/.zshrc   # macOS
```

### Limpar estado anterior (se necessário)
```bash
# Parar containers antigos
docker compose --profile siem down -v

# Limpar volumes (CUIDADO: remove dados!)
docker volume prune -f

# Limpar imagens não usadas
docker image prune -f
```

---

## Part 2: Verificação de Imagens Docker

Antes de iniciar containers, verifique que as imagens existem e estão corretas.

### Listar imagens locais
```bash
docker image ls | grep -E "(wazuh|backend|redis|postgres)"
```

### Build de imagens (se necessário)
```bash
# Backend agent (issue #30)
docker build -t buscador-backend:latest \
  -f backend/Dockerfile \
  backend/

# Worker agents (issue #97) ✨
docker build -t buscador-worker:latest \
  -f backend/Dockerfile.worker \
  backend/

# Wazuh manager (já está no docker-compose)
# Nada a fazer — será puxado automaticamente
```

### Verificar tags corretas
```bash
# Verifique que as imagens foram buildadas
docker image ls | grep -E "buscador-(backend|worker)"

# Esperado:
# buscador-backend    latest     <IMAGE_ID>   <DATE>   <SIZE>
# buscador-worker     latest     <IMAGE_ID>   <DATE>   <SIZE>
```

---

## Part 3: Inicialização de Containers

### Iniciar stack com SIEM profile
```bash
# Inicie com o profile 'siem' para ativar workers + Wazuh
docker compose --profile siem up -d

# Verifique que todos os containers iniciaram
docker compose ps

# Esperado:
# CONTAINER ID   IMAGE              STATUS             PORTS
# ...             wazuh              Up 2 minutes
# ...             redis              Up 2 minutes
# ...             postgres           Up 2 minutes
# ...             web_crawler_worker_1  Up 1 minute
# ...             web_crawler_worker_2  Up 1 minute
```

### Verificar logs iniciais
```bash
# Ver logs de startup (últimas 50 linhas)
docker compose logs -n 50 web_crawler_worker_1
docker compose logs -n 50 web_crawler_worker_2

# Procure por:
# - "Starting Celery worker" = worker iniciou ok
# - "Wazuh agent started" = agent iniciou ok
# - Nenhum "ERROR" ou "FATAL"
```

### Aguarde pela inicialização completa
```bash
# Os containers precisam ~30-60 segundos para:
# 1. Inicializar Wazuh manager
# 2. Enrolar agentes
# 3. Carregar regras
# 4. Inicializar workers

# Monitor em tempo real
docker compose logs -f

# Quando ver muitas linhas de "established" ou similares, tudo está pronto
# Pressione Ctrl+C para parar de monitorar
```

---

## Part 4: Verificação de Enrollment de Agentes

Verifique que os agentes enrolaram corretamente no Wazuh manager.

### Via API Wazuh (recomendado)
```bash
# Listar todos os agentes
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/agents?limit=1000 | jq '.data.items[] | {id: .id, name: .name, status: .status, version: .version}'

# Esperado:
# {
#   "id": "001",
#   "name": "worker-1",
#   "status": "active",
#   "version": "Wazuh v4.9.2"
# }
# {
#   "id": "002",
#   "name": "worker-2",
#   "status": "active",
#   "version": "Wazuh v4.9.2"
# }
# {
#   "id": "003",
#   "name": "backend-agent",
#   "status": "active",
#   "version": "Wazuh v4.9.2"
# }
```

### Se não aparecem agentes:
```bash
# Verifique o status do manager
docker compose exec wazuh service wazuh-manager status

# Verifique o log de enrollment
docker compose logs -f wazuh | grep -i "enrollment\|agent\|register"

# Verifique que os agentes estão tentando conectar
docker compose logs -f web_crawler_worker_1 | grep -i "wazuh\|ossec"

# Se ainda não funcionar, veja Part 8: Troubleshooting
```

### Contar agentes ativos
```bash
# Script para contar agentes por status
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/agents?limit=1000 | jq '.data.items | length'

# Esperado: 3 (worker-1, worker-2, backend-agent)
```

---

## Part 5: Validação de Regras Wazuh

Verifique que as 3 novas regras foram carregadas corretamente.

### Listar todas as rules
```bash
# Obter todas as rules (filtrar por IDs 100003, 100007, 100008)
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/rules?limit=10000 | \
  jq '.data.items[] | select(.id == 100003 or (.id >= 100007 and .id <= 100008)) | {id: .id, description: .description, level: .level, groups: .groups}'

# Esperado: 3 regras com IDs 100003, 100007, 100008
```

### Verificar conteúdo específico de cada rule
```bash
# Rule 100007: Worker startup
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/rules/100007 | jq '.data.items[0]'

# Rule 100008: Task failure
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/rules/100008 | jq '.data.items[0]'

# Rule 100003: Unauthorized network access
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/rules/100003 | jq '.data.items[0]'
```

### Verificar regras antigas (100001-100005)
```bash
# As 5 regras antigas devem continuar funcionando
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/rules?limit=10000 | \
  jq '.data.items[] | select(.id >= 100001 and .id <= 100005) | {id: .id, description: .description}'

# Esperado: 5 regras (issue #30 + issue #83)
```

---

## Part 6: Testes de Eventos Sintéticos

Inicie o script de teste automatizado que gera eventos sintéticos e valida que as regras disparam.

### Executar test harness
```bash
# A partir da raiz do repositório
bash infra/wazuh/tests/test_worker_agents.sh

# Este script:
# 1. Aguarda enrollment dos agentes (até 120s)
# 2. Verifica carregamento de regras
# 3. Gera eventos sintéticos
# 4. Valida que as regras disparam
# 5. Coleta logs e métricas
# 6. Retorna exit code 0 (sucesso) ou 1 (falha)
```

### Entender a saída do script
```bash
# Esperado: linhas como
# [OK] Agent worker-1 enrolled
# [OK] Agent worker-2 enrolled
# [OK] Rule 100007 loaded
# [OK] Rule 100008 loaded
# [OK] Rule 100003 loaded
# [SYNTHETIC] Firing Rule 100007...
# [ALERT] Rule 100007 fired successfully
# ...
```

### Verificar exit code
```bash
# Execute e capture o exit code
bash infra/wazuh/tests/test_worker_agents.sh
EXIT_CODE=$?

if [ $EXIT_CODE -eq 0 ]; then
  echo "✅ Todos os testes passaram!"
else
  echo "❌ Testes falharam (exit code: $EXIT_CODE)"
fi
```

---

## Part 7: Verificação de Logs

Examine os logs de diferentes fontes para validar que tudo funcionou.

### Logs do Wazuh manager
```bash
# Ver alerts em tempo real (formato JSON)
docker compose exec wazuh bash -c "tail -f /var/ossec/logs/alerts/alerts.json | jq ."

# Exemplo de alerta para Rule 100007 (worker startup):
# {
#   "timestamp": "2026-05-03T12:34:56.789+0000",
#   "rule": {
#     "level": 3,
#     "description": "Celery worker startup detected",
#     "id": "100007"
#   },
#   "agent": {
#     "id": "001",
#     "name": "worker-1"
#   },
#   "full_log": "..."
# }
```

### Logs dos workers
```bash
# Ver logs de worker-1
docker compose logs -f web_crawler_worker_1

# Procure por:
# - "Celery worker started" (início normal)
# - Linhas de task processing
# - Se houver erros, devem estar no level ERROR

# Ver logs de worker-2
docker compose logs -f web_crawler_worker_2
```

### Logs do agente Wazuh (dentro do worker)
```bash
# Conectar ao container do worker
docker compose exec web_crawler_worker_1 bash

# Uma vez dentro do container:
# Ver ossec.log (log do agente)
tail -f /var/ossec/logs/ossec.log

# Ver status do agente
/var/ossec/bin/wazuh-control status

# Sair do container
exit
```

### Contar eventos por tipo
```bash
# Contar quantas vezes cada rule foi disparada
docker compose exec wazuh bash -c "grep -o '\"id\": \"10000[6-8]\"' /var/ossec/logs/alerts/alerts.json | sort | uniq -c"

# Esperado algo como:
# 5 "id": "100007"  (worker startup)
# 3 "id": "100008"  (task failures)
# 2 "id": "100003"  (network access)
```

---

## Part 8: Troubleshooting

Se algo não funcionou, use estas estratégias de diagnóstico.

### Problema: Agentes não enrolam

**Sintomas:** `curl` na Part 4 não lista agentes, ou status é "inactive"

**Diagnóstico:**
```bash
# 1. Verifique que Wazuh está rodando
docker compose ps | grep wazuh
# Deve estar "Up"

# 2. Verifique conectividade entre worker e manager
docker compose exec web_crawler_worker_1 \
  bash -c "ping -c 3 wazuh"
# Deve ter 3 respostas, 0% packet loss

# 3. Verifique que portas estão abertas
docker compose exec wazuh bash -c "netstat -tuln | grep 1514"
docker compose exec wazuh bash -c "netstat -tuln | grep 1515"
# Ambas devem estar LISTENING

# 4. Verifique logs de enrollment
docker compose logs wazuh | grep -i "enrollment\|register\|error"
```

**Solução:**
```bash
# Restart do manager e workers
docker compose down
docker compose --profile siem up -d

# Aguarde 60 segundos
sleep 60

# Verificar novamente
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/agents | jq '.data.items[] | {name: .name, status: .status}'
```

### Problema: Regras não carregam

**Sintomas:** `curl` na Part 5 retorna menos de 8 regras (100001-100008)

**Diagnóstico:**
```bash
# 1. Verifique sintaxe do arquivo de regras
docker compose exec wazuh bash -c "wazuh-control status"

# 2. Verifique que o arquivo está sendo lido
docker compose exec wazuh bash -c "ls -la /var/ossec/ruleset/rules/ | grep osint"

# 3. Verifique logs de carregamento
docker compose logs wazuh | grep -i "rule\|load\|error"
```

**Solução:**
```bash
# Recarregar regras (via API)
curl -s -u admin:SecretPassword -X PUT \
  http://localhost:55000/api/manager/configuration/reload

# Ou via container
docker compose exec wazuh bash -c "/var/ossec/bin/wazuh-control restart"

# Aguarde 30 segundos e verifique novamente
```

### Problema: Eventos sintéticos não disparam

**Sintomas:** Script retorna exit code 1 ou eventos não aparecem em alerts.json

**Diagnóstico:**
```bash
# 1. Verifique que o script está gerando eventos
docker compose exec web_crawler_worker_1 bash -c "grep -i 'celery_task_failure' /var/ossec/logs/ossec.log | head -5"

# 2. Verifique que o manager recebe eventos
docker compose exec wazuh bash -c "grep -i 'celery_task_failure' /var/ossec/logs/archives/archives.json | head -5"

# 3. Verifique que as regras existem e têm IDs corretos
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/rules/100008 | jq '.data.items[0] | {id: .id, description: .description}'
```

**Solução:**
```bash
# Gerar evento manualmente
docker compose exec web_crawler_worker_1 bash -c "echo 'celery_task_failure: test' | /var/ossec/bin/agent-auth -m wazuh"

# Ou via logger
docker compose exec web_crawler_worker_1 bash -c "logger -t osint 'celery_task_failure: manual test'"

# Aguarde 10 segundos e verifique em alerts.json
```

### Problema: Container não inicia

**Sintomas:** `docker compose up` retorna erro, container morre imediatamente

**Diagnóstico:**
```bash
# Ver logs de erro
docker compose logs web_crawler_worker_1

# Verificar que imagem foi buildada
docker image ls | grep buscador-worker

# Verificar sintaxe do Dockerfile.worker
docker build --dry-run -f backend/Dockerfile.worker backend/
```

**Solução:**
```bash
# Rebuild da imagem
docker build --no-cache -t buscador-worker:latest \
  -f backend/Dockerfile.worker \
  backend/

# Restart
docker compose down
docker compose --profile siem up -d
```

### Problema: Porta 55000 recusa conexão

**Sintomas:** `curl: (7) Failed to connect`

**Diagnóstico:**
```bash
# Verifique que Wazuh API está listening
docker compose exec wazuh bash -c "netstat -tuln | grep 55000"

# Se não está, verifique que container está rodando
docker compose ps | grep wazuh
```

**Solução:**
```bash
# Aguarde mais tempo (API pode demorar 2+ minutos)
sleep 120

# Tente novamente
curl -s -u admin:SecretPassword \
  http://localhost:55000/api/agents | jq '.data.items | length'
```

---

## Part 9: Cleanup

Após testar, você pode parar os containers.

### Parar containers (manter volumes)
```bash
# Parar sem remover dados
docker compose --profile siem stop

# Mais tarde, pode reiniciar com
docker compose --profile siem start
```

### Remover containers (descartar dados)
```bash
# Remove containers mas mantém volumes
docker compose --profile siem down

# Para remover também volumes (CUIDADO!):
docker compose --profile siem down -v
```

### Verificar que tudo foi parado
```bash
# Listar containers
docker compose ps

# Esperado: nenhum container rodando ou lista vazia
```

### Desabilitar SIEM (volta ao padrão)
```bash
# Unset da variável de ambiente
unset SIEM_TRANSPORT

# Ou volte para noop
export SIEM_TRANSPORT=noop

# Verificar
echo $SIEM_TRANSPORT
```

---

## Resumo de Comandos

Para referência rápida, aqui estão todos os comandos principais:

```bash
# Setup
export SIEM_TRANSPORT=grpc
cp .env.example .env.local

# Build
docker build -t buscador-worker:latest -f backend/Dockerfile.worker backend/

# Iniciar
docker compose --profile siem up -d
sleep 60

# Verificar enrollment
curl -s -u admin:SecretPassword http://localhost:55000/api/agents | jq '.data.items[] | {name: .name, status: .status}'

# Verificar regras
curl -s -u admin:SecretPassword http://localhost:55000/api/rules?limit=10000 | jq '.data.items[] | select(.id == 100003 or .id >= 100007) | {id: .id, description: .description}'

# Testar
bash infra/wazuh/tests/test_worker_agents.sh

# Logs
docker compose logs -f web_crawler_worker_1
docker compose logs -f wazuh

# Cleanup
docker compose --profile siem down
```

---

## Status de Implementação

| Componente | Status | Issue |
|-----------|--------|-------|
| Dockerfile.worker | ✅ | #97 |
| entrypoint.worker.sh | ✅ | #97 |
| docker-compose.yml - workers | ✅ | #97 |
| Wazuh Rules 100003, 100007, 100008 | ✅ | #97 |
| Test harness | ✅ | #97 |
| Backend agent (issue #30) | ✅ | #30 |
| Documentação | ✅ | #97 |

---

**Precisa de ajuda?** Consulte `QUICK_REFERENCE.txt` ou `README.md` para links e contexto.
