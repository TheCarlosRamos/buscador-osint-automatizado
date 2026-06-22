# Relatório Parcial — Acompanhamento do Projeto Próprio sob Auditoria

**Disciplina:** Engenharia de Produto de Software (FGA0316) — Auditoria de Qualidade e DevSecOps · 2026.1<br>
**Programa:** Cooperação Acadêmica UnB / FCTE — Polícia Civil do Distrito Federal (PCDF)<br>
**Tipo de entrega:** Parcial (formativa) — complemento ao Relatório Parcial de Auditoria de Qualidade<br>
**Data deste relatório:** 22/06/2026

---

## 1. Identificação

| Campo | Valor |
|---|---|
| **Equipe (auditada)** | Dupla 01 — Grupo 01 |
| **Integrantes** | Maurício Machado (@MauricioMachadoFF) · Lucas Macedo Barboza (@Luckx98) |
| **Projeto** | DIFRAUDES — Buscador OSINT Automatizado (Projeto 03) |
| **Repositório** | `FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1` |
| **Avaliadores externos** | Dupla 05 (@moonshinerd, @Gxaite) · Investigadores da PCDF/CORF |

> **Propósito.** A avaliação de qualidade do programa é cruzada: enquanto a Dupla 01 audita a Dupla 05, o projeto da Dupla 01 é simultaneamente avaliado pela Dupla 05 e validado em uso real por investigadores da PCDF. Este relatório consolida **o que fizemos**, **o que foi avaliado** (por Dupla 05 e pela PCDF) e **os próximos passos** do nosso projeto, evidenciando capacidade crítica também como parte auditada.

---

## 2. O Que Fizemos (Fase 1)

O DIFRAUDES é um buscador OSINT federado que coleta dados em fontes públicas (DODF, DOU, Jusbrasil, Wikipedia, Google, LinkedIn, Facebook, Instagram, TikTok), gera dossiês com valor probatório e impõe controles de LGPD e cadeia de custódia.

**Entregas e práticas verificáveis (via `git`/`gh`):**

- **Processo de engenharia maduro:** 167 issues (149 fechadas) em 6 Épicos, GitHub Project ativo, 153 PRs (136 *merges*), Conventional Commits e convenção de branches (`feat/`, `fix/`, `ref/`), branch protection em `main`.
- **Produto:** renderizador de dossiê PDF com ReportLab (`backend/src/dossier/pdf_renderer.py`), fluxo de aprovação de dossiê, busca com progresso em tempo real (Server-Sent Events), painel de saúde dos scrapers, RBAC e pipeline ETL/NER.
- **Validade probatória:** cadeia de hash SHA-256 do audit log (migration `0032`), assinatura ICP-Brasil/TSA — aderente ao CPP Art. 158-B.
- **DevSecOps:** esteira com Ruff, Bandit, pytest+cobertura, ESLint/type-check/Vitest, Trivy, Safety, Semgrep, OWASP ZAP e gitleaks (bloqueio de segredos e PKCS12); segredos via HashiCorp Vault; `fail_under=60` em `backend/pyproject.toml`; teste de CI verificando que workers não vazam o IP institucional (`test_anonymity.py`).
- **Documentação:** 28 arquivos Markdown em `documentation/` (arquitetura, infraestrutura, ER em Mermaid+PNG, SecOps/anonimato), API via Swagger/OpenAPI do FastAPI.

---

## 3. O Que a Dupla 05 Avaliou

### 3.1 Avaliação cruzada por critérios (01/06/2026)

A Dupla 05 atribuiu nota com verificação direta do repositório (`git log`, `gh`), confrontando cada afirmação do relatório técnico com a evidência.

| Critério | Nota | Síntese |
|---|---|---|
| C1 — Contextualização e relevância | 9 | "Radar de inteligência" federado; impacto e alinhamento LGPD/CPP claros |
| C2 — Rastreabilidade dos RFs | 8 | RF01–RF06 sem *ghost features*; ressalva de **sobre-atribuição de autoria** de PRs |
| C4 — Boas práticas de engenharia | 9 | 167 issues, 6 Épicos, 153 PRs; falta `CONTRIBUTING.md` na raiz |
| C5 — Pipeline CI/CD | 9 | Esteira DevSecOps profissional; CI atual vermelho por **cota de Actions**; sem badge de cobertura |
| C6 — Segurança e LGPD | 9 | SAST/SCA múltiplos, Vault, hash SHA-256, expurgo de retenção |
| C7 — Documentação | 8 | Documentação rica, porém **README raiz mínimo** (17 linhas) |
| C9 — Verificabilidade das evidências | 8 | Evidências sólidas; pendências dependentes de CI ao vivo e de SonarQube |
| **Total** | **60/70** | **Nota final 8,6/10** |

**Achados-chave da Dupla 05:** (1) reconciliar autoria do relatório com os autores reais dos PRs (papel de tech lead/integrador vs. autoria de código); (2) restaurar CI verde e publicar badge de cobertura; (3) completar o README raiz; (4) adicionar `CONTRIBUTING.md`; (5) ativar SonarQube/SonarCloud com quality gate verificável.

### 3.2 Testes de usabilidade — UT-01…UT-10 (Etapa 4)

A Dupla 05 executou 10 casos de usabilidade (heurísticas de Nielsen) e registrou **um defeito real por caso** (issues #329–#338). A Dupla 01 **reproduziu, corrigiu e testou os 10 achados** na PR **#361** (commits `b4fe795`, `a139c94`), com implantação no `kiriland.unb.br/eps/grupo1`. As issues #329–#338 foram fechadas.

| UT / Issue | Defeito | Sev. | Status |
|---|---|---|---|
| UT-01 / #329 | Login envia campos vazios → 401 enganoso | Média | ✅ Corrigido |
| UT-02 / #330 | Dropdown de inquérito não fecha (clique-fora/Esc) | Média | ✅ Corrigido |
| UT-03 / #331 | SSE não renova token ao reconectar → stream cai em silêncio | Média | ✅ Corrigido |
| UT-04 / #332 | Filtros inconsistentes (datas no `onChange` vs. botão) | Média | ✅ Corrigido |
| UT-05 / #333 | `setInterval` sem `clearInterval` no unmount (vazamento) | Média | ✅ Corrigido |
| UT-06 / #334 | Investigador pode auto-aprovar o próprio dossiê | Alta | ✅ Corrigido |
| UT-07 / #335 | `window.open` pós-`await` → popup bloqueado, download falha | Alta | ✅ Corrigido |
| UT-08 / #336 | Segregação de funções na aprovação (quatro olhos) | Alta | ✅ Corrigido |
| UT-09 / #337 | Painel não distingue scraper com/sem proxy | Alta | ✅ Corrigido |
| UT-10 / #338 | Verificação de cadeia: falso-positivo com filtro por ator | Alta | ✅ Corrigido |

**Qualidade da entrega:** frontend `type-check` sem erros, ESLint 0 erros, 208 testes Vitest passando; backend 957 testes passando, Ruff limpo. Testes automatizados novos/atualizados para 7 dos achados; os de natureza temporal/integração (#331, #333) validados por inspeção e plano de teste manual (`documentation/manual-test-plan-cross-eval.md`).

---

## 4. O Que a PCDF Avaliou (uso real)

Investigadores da PCDF/CORF utilizaram o sistema em casos reais (com certeza prévia de presença do investigado em redes sociais e histórico de prisão). O feedback gerou 4 achados, todos rastreados em issues e corrigidos.

| # | Problema reportado | Sev. | Issue | Status |
|---|---|---|---|---|
| 1 | Busca não inicia mesmo com CPF válido ("Não foi possível iniciar a busca") | Crítica | #374 | ✅ Corrigido (PR #374/#378) |
| 2 | Conectores de redes sociais sem retorno (Instagram, TikTok, FB, LinkedIn) | Alta | #375 | ✅ Corrigido (#379 — limite de RAM do scraper headed) |
| 3 | Formato do nº de inquérito incompatível com o padrão PCDF (`xxxx/20xx`) | Média | #376 | ✅ Corrigido (PR #374/#378) |
| 4 | URLs do DODF/DOU não acessam o conteúdo referenciado | Alta | #377 | ✅ Corrigido (#383 — fim de URLs fabricadas) |

**Melhorias adicionais entregues:** abertura do Jusbrasil a todos os perfis (INVESTIGATOR, #380) e *feedback* de erro segmentado (dado inválido vs. serviço indisponível). Os achados da PCDF foram tratados como prioridade máxima por impactarem o fluxo investigativo real e a confiança na cadeia de custódia.

---

## 5. Síntese do Estado Atual

- **Avaliação cruzada (Dupla 05):** 8,6/10 — projeto apto à Fase 2; pendências são de **transparência e verificabilidade**, não de capacidade de engenharia.
- **Usabilidade (UT-01…UT-10):** 10/10 achados corrigidos, testados e implantados.
- **PCDF (uso real):** 4/4 achados corrigidos, incluindo o bloqueio crítico de início de busca.

**Pendências abertas a tratar até a Fase 2** (derivadas da avaliação cruzada, ainda não fechadas):

- Reconciliar autoria do relatório técnico (papel de liderança/integração vs. autoria de código) e reconhecer todos os contribuidores do grupo.
- Restaurar CI verde (runner self-hosted ou nova cota) e publicar badge/relatório de cobertura comprovando o threshold de 60%.
- Completar o `README.md` raiz (descrição, pré-requisitos, execução via docker-compose, testes) e adicionar `CONTRIBUTING.md` na raiz.
- Ativar SonarQube/SonarCloud com quality gate verificável e badge no README.

---

## 6. Próximos Passos (até 30/06/2026)

1. **Abrir/atualizar issues** para as 4 pendências da Seção 5, com responsável e prazo.
2. **Corrigir o relatório técnico** quanto à autoria real dos PRs (`gh pr list --json author,mergedBy`) e reconhecer os ~14 contribuidores do grupo.
3. **Restabelecer o gate de CI** (runner alternativo) e publicar badge de cobertura ≥ 60%.
4. **Completar `README.md` raiz** e adicionar `CONTRIBUTING.md`, referenciando a documentação em `documentation/`.
5. **Ativar SonarCloud** com quality gate e badge.
6. **Monitorar regressões** das correções de usabilidade e dos achados da PCDF no ambiente de homologação.
7. **Consolidar este acompanhamento** na entrega final de 30/06/2026.

---

*Declaração: este relatório reflete o estado verificável do projeto em 22/06/2026 (repositório, PRs, issues e implantação em homologação). Os achados externos (Dupla 05 e PCDF) e suas correções são rastreáveis por issue e PR. Documento de caráter preliminar até a consolidação final de 30/06/2026.*
