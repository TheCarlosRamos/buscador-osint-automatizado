# Integração com Wazuh SIEM — Relatório Inicial de Pesquisa

**Projeto:** Buscador OSINT Automatizado (PCDF / UnB)
**Grupo:** 32
**Data:** 2026-04-21
**Status:** Fase de Pesquisa (pré-implementação da issue #30)

---

## Sumário

1. [Visão Geral do Wazuh](#1-visão-geral-do-wazuh)
2. [Análise de Viabilidade](#2-análise-de-viabilidade)
3. [Regras de Alerta Personalizadas Identificadas](#3-regras-de-alerta-personalizadas-identificadas)
4. [Plano de Integração](#4-plano-de-integração)
5. [Procedimentos de Resposta a Incidentes](#5-procedimentos-de-resposta-a-incidentes)
6. [Cronograma de Implementação](#6-cronograma-de-implementação)
7. [Análise de Custos](#7-análise-de-custos)
8. [Por Onde Começar](#8-por-onde-começar)
9. [Avisos de Integração](#9-avisos-de-integração)

---

## 1. Visão Geral do Wazuh

### O que é o Wazuh?

Wazuh é uma plataforma gratuita e open source de SIEM (Gerenciamento de Informações e Eventos de Segurança) e XDR (Detecção e Resposta Estendida). Ele coleta, agrega e analisa eventos de segurança em toda a infraestrutura em tempo real, gerando alertas com base em regras configuráveis.

### Componentes Principais

| Componente          | Função                                                                                            |
| ------------------- | ------------------------------------------------------------------------------------------------- |
| **Wazuh Manager**   | Motor central: recebe eventos dos agentes, aplica regras, gera alertas e executa respostas ativas |
| **Wazuh Indexer**   | Backend de armazenamento baseado em OpenSearch                                                    |
| **Wazuh Dashboard** | Interface web acessível em `https://localhost:5601`                                               |
| **Wazuh Agents**    | Agentes leves (~50 MB) instalados nos hosts monitorados                                           |

### Papel na Arquitetura do Buscador OSINT

A arquitetura já define uma camada de monitoramento com o Wazuh como componente principal, monitorando:

* `AUTH_SVC` — autenticação (detecção de falhas de login)
* `API` — FastAPI (auditoria de buscas e chamadas não autorizadas)
* `ORCH` — orquestrador Celery (anomalias de fila)
* `PROXY` — Nginx (padrões de acesso)

---

## 2. Análise de Viabilidade

### 2.1 Modelo de Deploy: Docker Compose (Recomendado)

Uso do repositório oficial `wazuh-docker` com configuração single-node.

**Vantagens:**

* Compatível com stack atual (Redis, PostgreSQL, Vault)
* Sem necessidade de nova infraestrutura
* Imagens oficiais mantidas

*(código mantido igual)*

---

### 2.2 Requisitos de Recursos

| Componente | RAM         | CPU           | Disco      |
| ---------- | ----------- | ------------- | ---------- |
| Manager    | 2–4 GB      | 2 vCPU        | ~5 GB      |
| Indexer    | 2 GB        | 1–2 vCPU      | ~10 GB     |
| Dashboard  | 512 MB      | 0.5 vCPU      | mínimo     |
| Agentes    | ~50 MB cada | baixo         | mínimo     |
| **Total**  | **~7 GB**   | **~4–5 vCPU** | **~15 GB** |

---

### 2.3 Compatibilidade com Stack Atual

| Serviço    | Compatibilidade | Observações                 |
| ---------- | --------------- | --------------------------- |
| Redis      | Compatível      | Monitorar via Prometheus    |
| PostgreSQL | Compatível      | Requer `pgaudit`            |
| Vault      | Compatível      | Credenciais no Vault        |
| FastAPI    | Compatível      | Logs JSON                   |
| MinIO      | Parcial         | Requer integração adicional |

---

## 3. Regras de Alerta Personalizadas Identificadas

### 3.1 Regras Obrigatórias

| Categoria                     | Condição                 | Severidade |
| ----------------------------- | ------------------------ | ---------- |
| Falhas de login               | 5+ tentativas em 10 min  | Alta       |
| Busca sem número de inquérito | request sem `inquiry_id` | Média      |
| Acesso de rede não autorizado | acesso a IP interno      | Crítica    |
| Violação de evidência         | alteração em bucket      | Crítica    |

*(XML mantido igual)*

---

### 3.2 Regras Adicionais (Recomendadas)

* Anomalia de fila (Celery)
* Scraper abusivo
* Acesso indevido ao PostgreSQL
* Uso anômalo de secrets no Vault

---

## 4. Plano de Integração

### 4.1 Deploy de Agentes

| Container  | Necessário | Prioridade |
| ---------- | ---------- | ---------- |
| FastAPI    | Sim        | P0         |
| Workers    | Sim        | P1         |
| PostgreSQL | Opcional   | P2         |
| Redis      | Não        | —          |

---

### 4.2 Fluxo de Logs

* FastAPI → structlog → arquivo → agente
* PostgreSQL → pgaudit → agente
* MinIO → webhook → arquivo → agente
* Redis → Prometheus

---

### 4.3 Configuração do Agente

*(config mantida igual)*

---

## 5. Procedimentos de Resposta a Incidentes

### 5.1 Níveis de Severidade

| Nível | Severidade | SLA      |
| ----- | ---------- | -------- |
| 1–6   | Baixa      | 5 dias   |
| 7–9   | Média      | 24h      |
| 10–12 | Alta       | 4h       |
| 13–15 | Crítica    | Imediato |

---

### 5.2 Fluxo de Notificação

* Alertas → email/webhook
* Incidentes críticos → notificação LGPD (até 72h)

---

### 5.3 Quarentena de Evidências

* Lock WORM no MinIO
* Tag de quarentena
* Preservação da cadeia de custódia

---

### 5.4 Conformidade LGPD

Checklist de resposta a incidentes incluindo notificação à ANPD.

---

## 6. Cronograma de Implementação

| Fase | Descrição             | Esforço |
| ---- | --------------------- | ------- |
| F1   | Setup inicial         | 3–4h    |
| F2   | Primeiro agente       | 2–3h    |
| F3   | Integração de logs    | 4–6h    |
| F4   | Regras customizadas   | 3–4h    |
| F5   | Resposta a incidentes | 3–4h    |
| F6   | Validação             | 1–2h    |

---

## 7. Análise de Custos

* 100% gratuito (open source)
* Custo real: recursos computacionais (~7 GB RAM)

---

## 8. Por Onde Começar

1. Rodar Wazuh localmente
2. Alterar credenciais padrão
3. Registrar primeiro agente (FastAPI)
4. Integrar logs e regras

---

## 9. Avisos de Integração

### Pontos críticos:

* Rede Docker compartilhada
* `vm.max_map_count` obrigatório
* Conflitos de porta
* Alinhamento de logs JSON
* Instalação manual do `pgaudit`
* Integração complexa com MinIO
* Não usar agente no Redis
* Política de retenção (LGPD)
* Script de quarentena deve ser idempotente

---

## Referências

* Documentação oficial do Wazuh
* wazuh-docker
* Guia de regras customizadas
* LGPD Art. 48
* CPP Art. 158-B

