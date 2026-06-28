# Termo de Aceite de Software — Projeto 03

## DIFRAUDES — Buscador OSINT Automatizado

| Campo | Valor |
|---|---|
| **Projeto** | Projeto 03 — DIFRAUDES · Buscador OSINT Automatizado |
| **Organização cliente** | Polícia Civil do Distrito Federal (PCDF) / CORF — Coordenação de Repressão a Fraudes |
| **Fornecedor (equipe de desenvolvimento)** | Dupla 01 — Grupo 01 · UnB-FCTE |
| **Disciplina** | Engenharia de Produto de Software (FGA0316) — 2026.1 |
| **Programa** | Cooperação Acadêmica UnB / FCTE — Polícia Civil do Distrito Federal (PCDF) |
| **Repositório** | `FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1` |
| **Ambiente de homologação** | https://kiriland.unb.br/eps/grupo1/ |
| **Data de emissão** | 28 de junho de 2026 |
| **Versão do documento** | 1.0 |

---

## 1. Objeto

Este Termo de Aceite tem por objeto registrar formalmente que a **Polícia Civil do Distrito Federal (PCDF)**, na qualidade de cliente e validadora em uso real, **recebeu e avaliou** o software **DIFRAUDES — Buscador OSINT Automatizado** (Projeto 03), desenvolvido pela **Dupla 01 — Grupo 01** no âmbito da disciplina Engenharia de Produto de Software (FGA0316 — 2026.1), em cooperação acadêmica entre a UnB/FCTE e a PCDF.

O DIFRAUDES é um buscador OSINT federado que coleta dados em fontes públicas (DODF, DOU, Jusbrasil, Wikipedia, Google, LinkedIn, Facebook, Instagram e TikTok), gera dossiês com valor probatório e impõe controles de LGPD e cadeia de custódia.

---

## 2. Escopo Entregue e Verificado

A entrega contempla as seguintes capacidades, verificadas em ambiente de homologação e em uso real pela PCDF:

- **Busca federada** em fontes públicas com acompanhamento de progresso em tempo real (Server-Sent Events) e painel de saúde dos scrapers.
- **Geração de dossiê** em PDF (ReportLab) com resumo automático, organização de evidências e fluxo de aprovação ("quatro olhos" / segregação de funções).
- **Validade probatória:** cadeia de hash **SHA-256** do log de auditoria e assinatura ICP-Brasil/TSA, aderente ao **CPP Art. 158-B**.
- **Controle de acesso (RBAC)** e **log de auditoria** consultável, com ator, timestamp e metadados das ações sensíveis.
- **Conformidade LGPD:** minimização de dados, política de retenção/expurgo e anonimização do acesso às fontes (proteção do IP institucional).

---

## 3. Validações Realizadas

### 3.1 Testes de Usabilidade (UT-01 a UT-10)

Foram executados **10 casos de teste de usabilidade** (heurísticas de Nielsen), abrangendo login, criação de busca com geração automática de inquérito, acompanhamento em tempo real, listagem/filtragem de buscas, geração e visualização de dossiê, download de PDF, aprovação com carimbo "APROVADO", consulta de saúde dos scrapers e log de auditoria. Os **10 achados** correspondentes (issues #329–#338) foram **reproduzidos, corrigidos, testados e reimplantados** no ambiente de homologação.

> Referência: `casos-teste-usabilidade-difraudes.md` e `relatorio_parcial_projeto_proprio_grupo01.md` (Seção 3.2).

### 3.2 Validação em Uso Real pela PCDF

Investigadores da PCDF/CORF utilizaram o sistema em **casos reais** de investigação. O uso gerou **4 achados**, todos rastreados em issues e **corrigidos**:

| # | Achado reportado pela PCDF | Severidade | Issue | Status |
|---|---|---|---|---|
| 1 | Busca não inicia mesmo com CPF válido ("Não foi possível iniciar a busca") | Crítica | #374 | ✅ Corrigido |
| 2 | Conectores de redes sociais sem retorno (Instagram, TikTok, Facebook, LinkedIn) | Alta | #375 | ✅ Corrigido |
| 3 | Formato do nº de inquérito incompatível com o padrão PCDF (`xxxx/20xx`) | Média | #376 | ✅ Corrigido |
| 4 | URLs do DODF/DOU não acessam o conteúdo referenciado | Alta | #377 | ✅ Corrigido |

Melhorias adicionais entregues: abertura do Jusbrasil a todos os perfis (#380) e *feedback* de erro segmentado (dado inválido vs. serviço indisponível).

> Referência: `review_policia.md`.

### 3.3 Avaliação Cruzada (Dupla 05)

O projeto foi avaliado de forma independente pela Dupla 05, com nota final **8,6/10 (60/70)**, atestando maturidade de engenharia, pipeline DevSecOps, segurança e conformidade LGPD.

> Referência: `relatorio_parcial_projeto_proprio_grupo01.md` (Seção 3.1).

---

## 4. Ressalvas e Observações

- O ambiente `kiriland.unb.br` é um **servidor acadêmico compartilhado** e, nele, o **proxy residencial encontra-se indisponível**. Sem o proxy, as fontes protegidas por mecanismos anti-bot (Google, LinkedIn, Facebook, Instagram e TikTok) ficam **inacessíveis ou degradadas**, **reduzindo o conjunto de scrapers disponíveis** para a pesquisa do usuário — restando, na prática, as fontes sem anti-bot (DODF, DOU, Jusbrasil e Wikipedia). Trata-se de **limitação do ambiente de homologação**, não aplicável a uma implantação dedicada em produção com proxy residencial habilitado.

---

## 5. Declaração de Aceite

A **Polícia Civil do Distrito Federal (PCDF)** declara que **recebeu** o software **DIFRAUDES — Buscador OSINT Automatizado (Projeto 03)**, que o avaliou em uso real conforme registrado neste documento, e que os achados reportados foram tratados e corrigidos pela equipe de desenvolvimento.

Marque a opção aplicável:

- [ ] **ACEITE INTEGRAL** — o software atende aos requisitos validados e está apto ao uso.
- [ ] **ACEITE COM RESSALVAS** — o software é aceito condicionado às observações registradas no Anexo de Ressalvas.

**Observações da PCDF:**

_______________________________________________________________________________

_______________________________________________________________________________

---

## 6. Assinaturas

### Pela Polícia Civil do Distrito Federal (PCDF)

| Campo | Valor |
|---|---|
| Nome | __________________________________________ |
| Matrícula / Cargo | __________________________________________ |
| Unidade | CORF — Coordenação de Repressão a Fraudes |
| Data | _____ / _____ / 2026 |
| Assinatura | __________________________________________ |

### Pela Equipe de Desenvolvimento (Dupla 01 — Grupo 01 · UnB-FCTE)

| Nome | GitHub | Papel |
|---|---|---|
| Maurício Machado Fernandes Filho | @MauricioMachadoFF | Gerente do Projeto / Integração |
| Lucas Macedo Barboza | @Luckx98 | Desenvolvimento |

| Campo | Valor |
|---|---|
| Data | _____ / _____ / 2026 |
| Assinatura (representante) | __________________________________________ |

---

*Documento emitido em 28/06/2026. Os achados externos (Dupla 05 e PCDF) e suas correções são rastreáveis por issue e PR no repositório `FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1`.*
