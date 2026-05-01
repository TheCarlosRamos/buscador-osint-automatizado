# Termo de Abertura do Projeto (TAP)

## Buscador OSINT Automatizado — PCDF

| Campo                | Valor                                                        |
|----------------------|--------------------------------------------------------------|
| **Projeto**          | Buscador OSINT Automatizado                                  |
| **Organização**      | Polícia Civil do Distrito Federal (PCDF) / UnB-FCTE          |
| **Disciplina**       | Engenharia de Produto de Software (FGA0316) — 2026.1         |
| **Repositório**      | FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1 |
| **Data de Abertura** | 16 de abril de 2026                                          |
| **Versão**           | 1.0                                                          |

---

## 1. Gerente do Projeto

| Nome                                 | Matrícula   | Papel             |
|--------------------------------------|-------------|-------------------|
| Mauricio Machado Fernandes Filho     | 200041959   | Gerente do Projeto|

---

## 2. Equipe do Projeto

| Nome                  | Matrícula   | Grupo    | Responsabilidade Principal         |
|-----------------------|-------------|----------|------------------------------------|
| Integrante 1          | XXXXXXXXX   | Grupo 1  | Web Crawlers — Sistema de Filas    |
| Integrante 2          | XXXXXXXXX   | Grupo 11 | Banco de Dados (PostgreSQL + MinIO)|
| Integrante 3          | XXXXXXXXX   | Grupo 13 | Frontend + Camada de API           |
| Integrante 4          | XXXXXXXXX   | Grupo 15 | Backend — PDF + Mensageria         |
| Integrante 5          | XXXXXXXXX   | Grupo 16 | Backend — Assinatura + Dossiê      |
| Integrante 6          | XXXXXXXXX   | Grupo 17 | RAG (Retrieval-Augmented Generation)|
| Integrante 7          | XXXXXXXXX   | Grupo 26 | Web Crawlers — Workers + Proxy     |
| Integrante 8          | XXXXXXXXX   | Grupo 32 | SIEM (Wazuh)                       |

> **Nota:** Nomes e matrículas devem ser preenchidos conforme alocação definitiva dos integrantes.

---

## 3. Justificativa do Projeto

Investigadores da Polícia Civil do Distrito Federal (PCDF) gastam em média **8 horas por investigação** coletando manualmente informações de fontes abertas (OSINT) — redes sociais, portais jurídicos, diários oficiais e mecanismos de busca. Esse processo é:

- **Lento:** coleta manual em múltiplas fontes sem padronização;
- **Inconsistente:** cada investigador adota critérios diferentes de coleta e preservação;
- **Juridicamente frágil:** evidências sem cadeia de custódia adequada podem ser contestadas em juízo;
- **Arriscado:** acesso direto a fontes sem anonimização pode expor a identidade da PCDF.

O projeto visa resolver esses problemas por meio de uma ferramenta automatizada que reduza o tempo de coleta de **8 horas para aproximadamente 15 minutos**, padronize a geração de dossiês e garanta conformidade legal com a legislação brasileira vigente.

---

## 4. Objetivos do Projeto

### 4.1 Objetivo Geral

Desenvolver uma ferramenta de busca OSINT automatizada que realize pesquisas federadas em fontes públicas, gere dossiês com qualidade probatória e atenda aos requisitos de proteção de dados da LGPD.

### 4.2 Objetivos Específicos

1. **Busca Federada Multi-Fonte:** aceitar múltiplos tipos de entrada (CPF, nome completo, e-mail, telefone, apelido) e consultar simultaneamente redes sociais, portais jurídicos, diários oficiais e mecanismos de busca.
2. **Preservação de Evidências:** capturar screenshots automaticamente com hash SHA-256 e carimbo de tempo ICP-Brasil para garantir cadeia de custódia conforme CPP Art. 158-A a 158-F.
3. **Geração Automatizada de Dossiês:** produzir PDFs estruturados com resumo, links, cronologia, evidências e cadeia de custódia.
4. **Anonimização Operacional:** utilizar rotação de IP/VPN e User-Agent para proteger a identidade institucional.
5. **Conformidade LGPD:** implementar minimização de dados, políticas de retenção, trilha de auditoria e RIPD.
6. **Inferência de Vínculos:** identificar relacionamentos entre pessoas em diferentes fontes por meio de análise de grafos.
7. **Monitoramento e Segurança:** integrar SIEM (Wazuh) para detecção de ameaças em tempo real e auditoria completa.

---

## 5. Descrição do Produto

O Buscador OSINT Automatizado é um sistema web composto por:

- **Interface Web (Frontend):** aplicação React/TypeScript para submissão de buscas, acompanhamento de progresso, visualização de grafos de relacionamento e download de dossiês.
- **API Gateway (Backend):** servidor FastAPI que recebe requisições, orquestra filas de trabalho e gera dossiês em PDF.
- **Sistema de Filas (Queue):** Celery + Redis para distribuição assíncrona de tarefas de scraping com retry automático e Dead Letter Queue.
- **Workers de Coleta (Crawlers):** scrapers modulares (plugin) para cada fonte de dados, executados em containers isolados através de proxy farm para anonimização.
- **Camada de Evidência:** captura de screenshots com hashing SHA-256 e carimbo ICP-Brasil, armazenados de forma imutável.
- **Banco de Dados:** PostgreSQL para metadados, auditoria e controle de acesso; MinIO para armazenamento de evidências e dossiês.
- **SIEM:** Wazuh para monitoramento de segurança, alertas customizados e resposta a incidentes.
- **RAG:** módulo de busca semântica sobre dados OSINT coletados, utilizando LLM e banco vetorial.

---

## 6. Requisitos de Alto Nível

### 6.1 Requisitos Funcionais

| ID    | Requisito                 | Descrição                                                                 |
|-------|---------------------------|---------------------------------------------------------------------------|
| RF01  | Busca Multi-Entrada       | Aceitar CPF, nome completo, e-mail, telefone ou apelido como entrada      |
| RF02  | Agregação de Fontes       | Consultar redes sociais, Jusbrasil, diários oficiais, mecanismos de busca |
| RF03  | Web Scraping / API        | Extrair publicações, fotos de perfil e links de cada fonte                |
| RF04  | Captura de Evidências     | Screenshots automáticos com SHA-256 + carimbo ICP-Brasil                  |
| RF05  | Geração de Dossiê         | PDF com resumo, links, cronologia e cadeia de custódia                    |
| RF06  | Inferência de Vínculos    | Identificar relacionamentos entre pessoas em fontes distintas             |
| RF07  | Busca Semântica (RAG)     | Consultar dados coletados via LLM e banco vetorial                        |
| RF08  | Controle de Acesso (RBAC) | Perfis: INVESTIGADOR, SUPERVISOR, ADMINISTRADOR                          |
| RF09  | Trilha de Auditoria       | Registrar quem, o quê, quando e por quê em cada operação                  |

### 6.2 Requisitos Não Funcionais

| ID     | Requisito               | Critério                                                              |
|--------|--------------------------|-----------------------------------------------------------------------|
| RNF01  | Anonimato Operacional    | Rotação de IP (Proxy/VPN) e User-Agent em todas as coletas            |
| RNF02  | Extensibilidade (Plugin) | Novos scrapers sem alteração no núcleo do sistema                     |
| RNF03  | Escalabilidade           | Buscas assíncronas via filas Redis/Celery                             |
| RNF04  | Auditabilidade           | Log imutável de todas as operações (conformidade LGPD)                |
| RNF05  | Resiliência              | Tratamento de CAPTCHAs e timeouts sem interromper demais fontes       |
| RNF06  | Segurança                | TLS 1.3, AES-256, segmentação de rede, gestão de segredos via Vault  |
| RNF07  | Desempenho               | Redução de 8h para ~15min por investigação                            |

---

## 7. Escopo do Projeto

### 7.1 Dentro do Escopo

O projeto está organizado em **8 épicos** com **25 issues** no quadro do projeto:

#### Épico 1 — CI/CD + SecOps (Prioridade: Crítica)
Pipeline de integração contínua com gates de segurança em todos os PRs.

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #1    | Setting AI agents configuration (.claude/ folder)         | Alta       | Aberta  |
| #3    | Setting the CI/CD pipeline (GitHub Actions)               | Crítica    | Fechada |
| #4    | Implement SonarQube Community Edition integration         | Crítica    | Aberta  |

#### Épico 2 — Infraestrutura (Prioridade: Crítica)

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #2    | Setting the architecture for each layer                   | Crítica    | Aberta  |

#### Épico 3 — Frontend (Prioridade: Alta) — Grupo 13

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #6    | Epic: Frontend (React + TypeScript + Vite)                | —          | Aberta  |
| #12   | [Frontend] Setup — HTTP Client, Nginx, Dev Server         | Alta       | Aberta  |
| #13   | [Frontend] Authentication System — Login, Routes          | Crítica    | Aberta  |
| #14   | [Frontend] Dossier Generation UI — Search, Progress, Download | Alta   | Aberta  |
| #15   | [Frontend] Search for Existing Dossiers — List, Filter    | Alta       | Aberta  |

#### Épico 4 — Backend (Prioridade: Crítica) — Grupos 13, 15, 16

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #7    | Epic: Backend (FastAPI + Python)                          | —          | Aberta  |
| #16   | [Backend] API Layer — FastAPI Scaffold, Routing, Health   | Crítica    | Aberta  |
| #17   | [Backend] PDF Generation — Dossier PDFs, Chain of Custody | Alta       | Aberta  |
| #18   | [Backend] Kafka Message System — Async Notifications      | Crítica    | Aberta  |
| #19   | [Backend] ETL Layer — Extract/Transform/Load Pipeline     | Alta       | Aberta  |
| #20   | [Backend] Signature Layer — ICP-Brasil, SHA-256, Tamper   | Crítica    | Aberta  |
| #21   | [Backend] Dossier Generation Orchestration                | Crítica    | Aberta  |

#### Épico 5 — Web Crawlers (Prioridade: Crítica) — Grupos 1, 26

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #8    | Epic: Web Crawlers (Scrapers + Workers)                   | —          | Aberta  |
| #22   | [Crawlers] Social Media & Legal Crawlers — Modular        | Alta       | Aberta  |
| #23   | [Crawlers] Worker Architecture — Containers, Scaling      | Alta       | Aberta  |
| #24   | [Crawlers] IP Rotation / Proxy VPN — Anonymity            | Crítica    | Aberta  |
| #25   | [Crawlers] Queue System — Celery + Redis, Retry, DLQ      | Crítica    | Aberta  |

#### Épico 6 — Banco de Dados (Prioridade: Crítica) — Grupo 11

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #9    | Epic: Banco de Dados (PostgreSQL + MinIO + Vector/Graph)  | —          | Aberta  |
| #26   | [Database] Metadata Storage — PostgreSQL Schema, RBAC     | Crítica    | Aberta  |
| #27   | [Database] Image Storage — MinIO, Evidence Screenshots    | Crítica    | Aberta  |
| #28   | [Database] Documents/Dossier Storage — PDF, Retention     | Alta       | Aberta  |
| #29   | [Database] Vector/Graph Database — RAG + Relationships    | Alta       | Aberta  |

#### Épico 7 — SIEM / Wazuh (Prioridade: Crítica) — Grupo 32

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #10   | Epic: Integracao SIEM (Wazuh)                             | —          | Concluída |
| #30   | [SIEM] Wazuh System Setup — Deploy, Dashboard, Alerts     | Crítica    | Concluída |
| #31   | [SIEM] Documentation — Guides, Custom Rules, Procedures   | —          | Concluída |
| #83   | [SIEM] Emit Wazuh alert on account lockout (5 failed logins) | Alta    | Concluída |
| #97   | [SIEM] Wazuh agents on Celery workers / web_crawlers      | —          | Aberta (deferred) |

#### Épico 8 — RAG (Prioridade: Alta) — Grupo 17

| Issue | Título                                                    | Prioridade | Status  |
|-------|-----------------------------------------------------------|------------|---------|
| #11   | Epic: RAG (Retrieval-Augmented Generation)                | —          | Aberta  |
| #32   | [RAG] Semantic Search — LLM, Framework, Vector Store      | Alta       | Aberta  |

### 7.2 Fora do Escopo

- Desenvolvimento de scrapers para fontes que exigem autorização judicial (dados privados);
- Implantação em ambiente de produção da PCDF (apenas staging/demonstração);
- Homologação jurídica formal junto ao Ministério Público;
- Treinamento operacional dos investigadores;
- Migração para Kubernetes (arquitetura preparada, mas não executada nesta fase).

---

## 8. Stack Tecnológica

Todas as tecnologias foram escolhidas com **custo zero de licenciamento**, maturidade e capacidade de migração futura.

| Camada              | Tecnologia                | Justificativa                                               |
|---------------------|---------------------------|-------------------------------------------------------------|
| Frontend            | React + TypeScript + Vite | Ecossistema de visualização de grafos (D3.js, Cytoscape.js) |
| Backend API         | Python 3.12 + FastAPI     | Async nativo, OpenAPI automática, Pydantic                   |
| Fila de Mensagens   | Redis 7 + Celery 5.4+     | Broker + cache + result backend em serviço único             |
| Banco de Dados      | PostgreSQL 16             | ACID, suporte JSON, particionamento nativo                   |
| Armazenamento       | MinIO                     | S3-compatível, migração futura para AWS/Azure                |
| SIEM                | Wazuh                     | 100% open-source, módulos LGPD/GDPR                         |
| Segredos            | HashiCorp Vault           | Rotação automática de chaves, trilha de auditoria            |
| Scan de Containers  | Trivy                     | Rápido, offline, integrado ao CI                             |
| Análise de Código   | SonarCloud                | Detecção de segredos, quality gates, cobertura               |
| CI/CD               | GitHub Actions            | Tier gratuito, sem infraestrutura self-hosted                |
| Load Balancer       | Nginx                     | TLS 1.3, proxy reverso, leve                                 |
| Orquestração        | Docker Compose            | Mínimo para MVP, migração clara para Kubernetes              |

---

## 9. Partes Interessadas (Stakeholders)

| Papel                    | Responsável                                  | Interesse Principal                            |
|--------------------------|----------------------------------------------|------------------------------------------------|
| Patrocinador (Executive) | Chefia da Divisão de Inteligência — PCDF     | Supervisão estratégica, caso de negócio         |
| Gerente do Projeto       | Mauricio Machado Fernandes Filho (200041959) | Coordenação técnica e gestão do cronograma      |
| Representante do Usuário | Agentes e analistas de inteligência — PCDF   | Definição de requisitos, validação de entregas  |
| Fornecedor Técnico       | Coordenação CyLab/UnB + especialista em redes| Suporte técnico, infraestrutura de rede         |
| Garantia do Projeto      | Assessoria Jurídica — PCDF                   | Conformidade legal (LGPD, CPP, Marco Civil)     |
| Equipe de Desenvolvimento| Grupos 1, 11, 13, 15, 16, 17, 26, 32        | Implementação dos épicos e entregas técnicas    |
| Orientador Acadêmico     | Professor(a) — FGA/UnB                       | Avaliação acadêmica, orientação metodológica    |

---

## 10. Marcos do Projeto (Milestones)

O projeto segue uma abordagem por estágios baseada em PRINCE2, com dependências claras entre épicos.

| Marco  | Descrição                                         | Épicos Relacionados     | Entrega Esperada                                           |
|--------|---------------------------------------------------|-------------------------|------------------------------------------------------------|
| **M1** | CI/CD + SecOps operacional                        | Épico 1                 | Pipeline com gates Ruff + Bandit + Safety + SonarCloud     |
| **M2** | Infraestrutura base funcional                     | Épico 2, 6 (Database)   | `docker compose up` levanta toda a stack                   |
| **M3** | Sistema de filas e workers funcionais             | Épico 5 (Crawlers)      | Celery/Redis com retry, DLQ e proxy farm operacionais      |
| **M4** | Backend core + primeiros scrapers                 | Épico 4, 5              | API Gateway + 2-3 scrapers iniciais com evidência          |
| **M5** | Captura de evidências + geração de dossiê         | Épico 4                 | Screenshots + SHA-256 + PDF com cadeia de custódia          |
| **M6** | Frontend funcional                                | Épico 3                 | Busca, progresso, download de dossiê e grafos              |
| **M7** | SIEM + RAG integrados                             | Épico 7, 8              | Wazuh monitorando + busca semântica sobre dados coletados  |
| **M8** | MVP completo para demonstração                    | Todos                   | Fluxo ponta a ponta: busca → evidência → dossiê → auditoria|

---

## 11. Análise de Riscos

| ID   | Risco                                        | Probabilidade | Impacto  | Estratégia de Mitigação                                                      |
|------|----------------------------------------------|---------------|----------|------------------------------------------------------------------------------|
| R01  | Uso ilegal da ferramenta (busca sem mandado)  | Média         | Crítico  | Auditoria obrigatória; vincular busca a número de inquérito formal            |
| R02  | Bloqueio de IP/conta nas fontes               | Alta          | Alto     | Proxy farm com rotação; fallback para APIs oficiais                           |
| R03  | Quebra de scraper (mudança de layout)         | Alta          | Alto     | Arquitetura plugin; health check contínuo                                     |
| R04  | Bloqueio por CAPTCHA                          | Alta          | Médio    | Serviço anti-CAPTCHA; rotação de proxy; cache de resultados                   |
| R05  | Vazamento de identidade da PCDF               | Baixa         | Crítico  | VPN dedicada; rotação de User-Agent; zero IPs diretos                         |
| R06  | Evidência contestada em juízo                 | Média         | Alto     | SHA-256 + carimbo ICP-Brasil; cadeia de custódia imutável                     |
| R07  | Coleta inadvertida de PII                     | Média         | Alto     | Filtros LGPD; retenção mínima; anonimização automática                        |
| R08  | Indisponibilidade de infraestrutura           | Baixa         | Alto     | Docker Compose reproduzível; backups automatizados                            |
| R09  | Rotatividade de membros da equipe             | Média         | Médio    | Documentação técnica completa; CI/CD automatizado; code review obrigatório    |

---

## 12. Premissas

1. A infraestrutura de rede da UnB/PCDF estará disponível para o ambiente de desenvolvimento e staging.
2. Os integrantes da equipe possuem conhecimento básico em Python, Docker e Git.
3. As fontes públicas de dados (redes sociais, diários oficiais) permanecerão acessíveis durante o desenvolvimento.
4. O projeto será conduzido dentro do semestre letivo 2026.1, com dedicação compatível com a disciplina EPS.
5. A PCDF fornecerá requisitos e feedback sobre os dossiês gerados.
6. O tier gratuito do GitHub Actions e SonarCloud será suficiente para as necessidades de CI/CD.

---

## 13. Restrições

1. **Orçamento:** custo zero ou mínimo — apenas tecnologias open-source e tiers gratuitos.
2. **Prazo:** limitado ao semestre letivo 2026.1.
3. **Legal:** toda coleta deve respeitar LGPD (Lei 13.709/2018), Marco Civil da Internet (Lei 12.965/2014) e CPP Art. 158-A a 158-F.
4. **Segurança:** nenhum segredo hardcoded; todos os PRs devem passar por gates de segurança (Ruff, Bandit, Safety, SonarCloud).
5. **Escopo:** apenas fontes de dados públicas; dados privados exigem autorização judicial e estão fora do escopo.
6. **Infraestrutura:** Docker Compose para dev/staging; Kubernetes apenas como arquitetura futura.

---

## 14. Critérios de Sucesso

| #  | Critério                                                                              |
|----|---------------------------------------------------------------------------------------|
| 1  | Pipeline CI/CD com gates de segurança bloqueando PRs que não atendam os padrões       |
| 2  | Busca federada funcional com pelo menos 3 fontes consultadas simultaneamente          |
| 3  | Evidências capturadas com SHA-256 e carimbo ICP-Brasil verificáveis                   |
| 4  | Dossiê em PDF gerado automaticamente com cadeia de custódia                           |
| 5  | Trilha de auditoria completa (quem, o quê, quando, por quê, qual inquérito)           |
| 6  | Autenticação e controle de acesso RBAC implementados                                  |
| 7  | Cobertura de testes >= 60% (enforced no CI)                                           |
| 8  | Anonimização operacional via proxy farm com rotação de IP                             |
| 9  | SIEM (Wazuh) monitorando o sistema com alertas customizados                           |
| 10 | Conformidade LGPD documentada (RIPD, política de retenção, minimização de dados)      |

---

## 15. Referências

- **Análise Completa do Projeto:** `documentation/analysis/Projeto_02_Buscador_OSINT_Analise.md`
- **Síntese PRINCE2 + PMBOK:** `documentation/analysis/PRINCE2_e_PMBOK_Sintese.md`
- **Diagramas de Arquitetura:** `documentation/diagrams/Diagramas_Buscador_OSINT.md`
- **Arquitetura do Sistema de Filas:** `backend/QUEUE_ARCHITECTURE.md`
- **Integração SonarCloud:** `sonarqube_integration.md`
- **Padrões de Código e Segurança:** `CLAUDE.md`
- **SecOps Report:** `documentation/secops/REPORT.md`

---

*Documento gerado em 16 de abril de 2026 — Versão 1.0*
