# Relatório Parcial — Auditoria de Qualidade

**Disciplina:** Engenharia de Produto de Software (FGA0316) — Auditoria de Qualidade e DevSecOps · 2026.1<br>
**Programa:** Cooperação Acadêmica UnB / FCTE — Polícia Civil do Distrito Federal (PCDF)<br>
**Tipo de entrega:** Parcial (formativa) — base para a entrega final de 30/06/2026<br>
**Data deste relatório:** 22/06/2026

---

## 1. Identificação da Auditoria

| Campo | Valor |
|---|---|
| **Equipe auditora** | Dupla 01 — Grupo 01 |
| **Integrantes auditores** | Maurício Machado (@MauricioMachadoFF) · Lucas Macedo Barboza (@Luckx98) |
| **Equipe auditada** | Dupla 05 — Grupo 05 |
| **Integrantes da equipe auditada** | Victor Hugo Lima Schmidt (@moonshinerd) · Gabriel Reis Scheidt (@Gxaite) |
| **Projeto auditado** | Analisador Semântico de Documentos (PCDF) — Projeto 04 |
| **Repositório auditado** | `FCTE-UNB-EPS5/eps5-analisador-semantico-documentos` |
| **Período de cobertura analisado** | 15/03/2026 a 18/05/2026 (Fase 1 — Produção) |

> **Nota de simetria.** A avaliação foi cruzada: a Dupla 05 audita simultaneamente o projeto da Dupla 01 (Buscador OSINT Automatizado). Esta condição dá à equipe auditora vivência prática como parte auditada, fortalecendo a capacidade crítica aplicada nesta auditoria. O acompanhamento do próprio projeto sob auditoria é apresentado em relatório complementar (`relatorio_parcial_projeto_proprio_grupo01`).

---

## 2. Plano de Auditoria Atualizado

### 2.1 Escopo

Auditoria de qualidade de produto e de processo de engenharia do **Analisador Semântico de Documentos**, abrangendo:

- Aderência do produto ao problema declarado e ao domínio investigativo da PCDF;
- Rastreabilidade entre requisitos declarados e evidências verificáveis no repositório (RF→PR/commit);
- Práticas de engenharia de software (issues, Épicos, branches, commits, PRs, revisão, proteção de branch);
- Pipeline de CI/CD e automação de qualidade (lint, testes, cobertura, gates);
- Segurança e conformidade (DevSecOps + LGPD): segredos, SAST/SCA, criptografia, auditoria;
- Documentação técnica e operacional;
- Qualidade e verificabilidade das evidências obrigatórias;
- Usabilidade do produto sob heurísticas de Nielsen (casos UT-01…UT-07).

Está **fora de escopo** a avaliação de mérito acadêmico individual dos integrantes da equipe auditada e qualquer juízo não sustentado por evidência verificável.

### 2.2 Critérios adotados

Critérios herdados do instrumento oficial de avaliação cruzada do programa (peso 10 pontos cada):

| ID | Critério |
|---|---|
| C1 | Contextualização e Relevância do Problema |
| C2 | Completude e Rastreabilidade dos Requisitos Funcionais |
| C4 | Boas Práticas de Engenharia de Software |
| C5 | Pipeline CI/CD e Automação de Qualidade |
| C6 | Segurança e Conformidade (DevSecOps + LGPD) |
| C7 | Documentação Técnica e Operacional |
| C9 | Qualidade e Verificabilidade das Evidências Obrigatórias |

Complementarmente, a usabilidade foi avaliada por **heurísticas de Nielsen** em 7 casos de teste de alto valor (UT-01…UT-07), mapeados às issues #61–#67 do repositório auditado.

### 2.3 Artefatos analisados

- Relatório técnico da equipe auditada (`grupo05_avv.pdf`);
- Repositório GitHub: código-fonte, histórico de commits, PRs e issues;
- Pipeline de CI (`ci.yml`) e configuração de qualidade/segurança (Bandit, pip-audit, ESLint, npm audit);
- Documentação publicada (site MkDocs Material / GitHub Pages, `architecture.md`, `IMPLEMENTATION_SUMMARY.md`);
- `docker-compose.yml` (dev e prod) e scripts de deploy;
- Vídeo de demonstração técnica.

### 2.4 Cronograma executado até o momento

| # | Etapa | Prazo | Status |
|---|---|---|---|
| 1 | Autoavaliação da própria dupla | 29/05/2026 | ✅ Concluída |
| 2 | Avaliação cruzada — preenchimento do template (C1–C9) | 01/06/2026 | ✅ Concluída — nota preliminar **8,1/10** |
| 3 | Elaboração dos casos de teste de usabilidade (UT-01…UT-07) | 04/06/2026 (revisão 13/06) | ✅ Concluída — issues #61–#67 abertas |
| 4 | Execução dos testes de usabilidade e consolidação | 15/06/2026 | 🟡 Em consolidação |

### 2.5 Cronograma restante até a entrega final (30/06/2026)

| Atividade | Janela prevista |
|---|---|
| Re-verificação do repositório auditado (correções implementadas pela Dupla 05 na Etapa 5) | 23–26/06 |
| Consolidação dos resultados UT-01…UT-07 com evidências (screenshots) | 23–26/06 |
| Re-pontuação dos critérios C1–C9 com base nas evidências mais recentes | 27–28/06 |
| Redação do parecer final e recomendações priorizadas | 28–29/06 |
| Revisão, fechamento e entrega final | 30/06 |

---

## 3. Evidências Coletadas

Evidências preliminares verificadas diretamente no repositório e artefatos publicados:

| # | Tipo de evidência | Detalhe / Localização | Verificação |
|---|---|---|---|
| E1 | Repositório GitHub | `FCTE-UNB-EPS5/eps5-analisador-semantico-documentos` — ativo e público | ✅ Verificado |
| E2 | Issues / Épicos | 24 issues mapeadas em GitHub Projects, Épicos D1–D8 | ✅ Verificado |
| E3 | Issues de usabilidade | #61–#67 abertas pela Dupla 01, uma por caso UT | ✅ Abertas |
| E4 | Pull Requests | RF01→PR #32, RF02→PR #37, RF04→PR #44, RF05→PR #30, RF06→PRs #35/#48 | ✅ Verificável |
| E5 | Documentação | Site MkDocs Material (GitHub Pages), `architecture.md`, `IMPLEMENTATION_SUMMARY.md` | ✅ Acessível |
| E6 | Arquitetura | Pipeline NLP: OCR → chunking → NER → correferência → indexação vetorial (Qdrant) → "Judge LLM" | ✅ Documentada |
| E7 | Pipeline CI/CD | `ci.yml` com path-filtering, jobs pytest, Bandit+pip-audit, ESLint+npm audit+Vitest, gate `ci-pass` | ✅ Verificado |
| E8 | Testes | 26 arquivos de teste no backend e 14 no frontend; execução paralela `pytest -n auto` | ✅ Verificado |
| E9 | DevSecOps | SAST (Bandit), SCA (pip-audit), Husky pre-commit (lint+testes), gate bloqueante de merge | ✅ Verificado |
| E10 | Segurança / LGPD | AES-256-GCM (`crypto_service.py`), JWT+bcrypt, audit trail com ownership, `.env.*.example` sem segredos | ✅ Verificado |
| E11 | SonarQube | Declarado no checklist, **não localizado** como job no `ci.yml` | ⚠️ Pendente |
| E12 | Vídeo de demonstração | Declarado no checklist como entregue | 🟡 A validar (duração/conteúdo) |

---

## 4. Achados Preliminares

> **Quadro de pontuação preliminar (Etapa 2):** C1=9 · C2=8 · C4=8 · C5=8 · C6=8 · C7=8 · C9=8 → **Total 57/70 · Nota 8,1/10.** Projeto tecnicamente apto à Fase 2; achados são predominantemente de transparência e verificabilidade, não de capacidade de engenharia.

### 4.1 Não Conformidades Críticas

Nenhuma não conformidade crítica identificada até o momento.

### 4.2 Não Conformidades Maiores

- **NC-M1 — Bus factor = 1 (concentração de propriedade técnica).** 5 dos 6 RFs e toda a liderança técnica (arquitetura, CI/CD, frontend, backend, deploy) concentram-se em um único integrante (Víctor Schmidt). Risco estrutural de continuidade na Fase 2. *(Critério C2 / Q2)*
- **NC-M2 — Ausência de threshold de cobertura no CI.** O job pytest não usa `--cov-fail-under`; sem badge nem relatório publicado, a cobertura é opaca a avaliadores externos, mesmo com ~273 testes declarados. *(Critério C5)*
- **NC-M3 — Divergência de rastreabilidade RF↔repositório.** A numeração de RFs do relatório diverge da de `docs/content/architecture.md` (ex.: "RF02" do PDF = busca vetorial; no repo = NER), dificultando a validação cruzada. *(Critério C2)*

### 4.3 Não Conformidades Menores

- **NC-m1** — Ausência de `CONTRIBUTING.md` na raiz; convenções de branch/commit adotadas na prática, mas não documentadas. *(C4)*
- **NC-m2** — Ausência de `CODE_OF_CONDUCT.md` e de `SECURITY.md` (caminho de reporte de vulnerabilidades indefinido). *(C4/C7)*
- **NC-m3** — `main` sem branch protection (permite push direto). *(C4)*
- **NC-m4** — Frontend sem README dedicado; OpenAPI apenas gerado em runtime, sem spec versionada. *(C7)*

### 4.4 Observações

- **OB-1** — 14 CVEs ativos na lista de *ignore* do pip-audit (inclui Pillow, CVE-2026-25990) com comentários explicativos, porém **sem plano nem prazo de resolução** — aceitação tácita de risco. *(C6)*
- **OB-2** — SonarQube marcado como entregue no checklist, mas não identificado como job no `ci.yml`; pode existir externamente (SonarCloud), porém não é verificável a partir do repositório. *(C5/C9)*
- **OB-3** — Ausência de rotina automatizada de expurgo/retenção de dados (LGPD Art. 16), relevante para documentos de inquérito com dados pessoais. *(C6)*

### 4.5 Oportunidades de Melhoria

| ID | Critério | Prioridade | Recomendação |
|---|---|---|---|
| MEL-01 | C5 | Alta | Definir e aplicar threshold mínimo de cobertura (`--cov-fail-under=60`) + badge no README |
| MEL-02 | C4 | Média | Criar `CONTRIBUTING.md`, `pull_request_template.md` e branch protection em `main` |
| MEL-03 | C6 | Média | Plano de resolução dos 14 CVEs ignorados (uma issue por CVE, com prazo) |
| MEL-04 | C2 | Alta | Alinhar a tabela de RFs do relatório à numeração oficial de `architecture.md` |
| MEL-05 | C2 | Média | Incluir seção de RNFs (RNF01–RNF05) com evidências de atendimento |
| MEL-06 | C9 | Alta | Substituir checklist de caixas marcadas por evidências com URLs verificáveis |
| MEL-07 | C7 | Média | Detalhar paridade UnB–PCDF e corrigir versões do stack de IA |

### 4.6 Boas Práticas Identificadas

- Pipeline NLP end-to-end para detecção de contradições, com comparação N×N de até 5 documentos e heatmap (PR #48) — diferencial técnico forte e aderente ao domínio.
- Criptografia AES-256-GCM para relatórios sensíveis; autenticação JWT+bcrypt; audit trail com validação de *ownership* (LGPD).
- Husky com pre-commit executando lint + testes em paralelo (frontend e backend) antes do push.
- CI com *path-based filtering* (dorny/paths-filter) e gate `ci-pass` bloqueante.
- Documentação MkDocs Material exemplar; `IMPLEMENTATION_SUMMARY.md` com contratos de API, matriz de testes e critérios de aceite.
- Documentação explícita de 14 CVEs ignorados com justificativa — transparência (embora careça de plano de resolução).

---

## 5. Riscos para a Conclusão da Auditoria

| ID | Risco | Impacto | Mitigação |
|---|---|---|---|
| R1 | Sem acesso de escrita / interno ao repositório auditado (apenas leitura pública) | Médio | Restringir achados a evidências públicas verificáveis (git/gh, CI, Pages) |
| R2 | Evidência de SonarQube não verificável a partir do repositório | Médio | Solicitar à Dupla 05 link público do dashboard SonarCloud; do contrário, registrar como pendência |
| R3 | Servidor de homologação compartilhado (`kiriland.unb.br`) com recursos limitados | Médio | Considerar limitações de ambiente como esperadas; não classificar lentidão de proxy/LLM como defeito |
| R4 | Correções da Etapa 5 podem alterar o estado do projeto antes de 30/06 | Médio | Re-verificar o repositório imediatamente antes da entrega final e re-pontuar |
| R5 | Validação de conteúdo/duração do vídeo de demonstração pendente | Baixo | Confirmar link e duração na consolidação final |
| R6 | Janela curta até 30/06 concorrendo com correções do próprio projeto | Médio | Cronograma dedicado (Seção 2.5) com folga de revisão em 30/06 |

---

## 6. Próximos Passos (até 30/06/2026)

1. **Re-verificar o repositório auditado** quanto às correções implementadas pela Dupla 05 na Etapa 5 (issues #61–#67 e melhorias MEL-01…07).
2. **Consolidar os resultados UT-01…UT-07** com evidências (screenshots) e severidade, fechando a folha de registro de usabilidade.
3. **Re-pontuar os critérios C1–C9** com base nas evidências mais recentes, registrando variações em relação à nota preliminar 8,1/10.
4. **Confirmar a conformidade LGPD** quanto a retenção/expurgo e minimização de dados de inquérito.
5. **Verificar o status dos 14 CVEs** ignorados e a existência de plano de resolução.
6. **Redigir o parecer final** com classificação consolidada de achados, recomendações priorizadas e conclusão sobre aptidão à Fase 2.
7. **Revisar e entregar** o relatório final consolidado em 30/06/2026.

---

*Declaração da equipe auditora: esta auditoria foi conduzida com base exclusiva em evidências técnicas verificáveis — relatório técnico, repositório GitHub, pipeline de CI e artefatos publicados — sem influência de relações pessoais com a equipe auditada. As notas e justificativas refletem análise honesta e fundamentada, e têm caráter preliminar até a consolidação final de 30/06/2026.*
