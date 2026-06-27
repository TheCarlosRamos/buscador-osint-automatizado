# Relatório de Custos Operacionais — DIFRAUDES (Buscador OSINT Automatizado)

**Equipe:** Dupla 01 — Grupo 01 (Maurício Machado · Lucas Macedo Barboza)
**Projeto:** DIFRAUDES — Buscador OSINT Automatizado (Projeto 03) · PCDF / UnB-FCTE
**Disciplina:** Engenharia de Produto de Software (FGA0316) — 2026.1
**Data:** 27/06/2026 · **Versão:** 1.0

---

## 1. Sumário Executivo

Este relatório estima o **custo mensal de operação** do DIFRAUDES com base na arquitetura
real do sistema (`docker-compose.yml`, `documentation/`, `.env.example`) e no **cenário de
uso planejado** descrito no TAP (substituir ~8 h de coleta manual por ~15 min automatizados,
operado por uma unidade de inteligência da PCDF/CORF).

A stack foi desenhada para **custo de licenciamento zero** (100 % open-source self-hosted).
Os únicos custos recorrentes são: **um serviço de proxy residencial**, **uma API de LLM
sob demanda (OpenRouter)** e, opcionalmente em produção, **hospedagem (VPS)** e **carimbo
do tempo homologado ICP-Brasil**.

| Configuração | Proxy | LLM | Hospedagem | Carimbo do tempo | **Total/mês** |
|---|---|---|---|---|---|
| **Atual** (homologação — kiriland/UnB + FreeTSA) | US$ 3,00 | ~US$ 3,30 | US$ 0 (lab UnB) | US$ 0 (FreeTSA) | **~US$ 6,30 · ~R$ 34** |
| **Produção** (VPS próprio + ICP-Brasil) | US$ 3,00 | ~US$ 3,30 | ~US$ 35 | ~US$ 147¹ | **~US$ 188 · ~R$ 1.016** |

> ¹ Estimativa do carimbo do tempo ICP-Brasil sujeita a cotação formal (ver §4.3). É o
> item mais variável e o único que escala com o volume de evidências — todos os demais
> custos são essencialmente fixos.

**Conclusão:** no cenário esperado (~660 investigações/mês), o **custo marginal por
investigação fica abaixo de US$ 0,01** (proxy + LLM), ou **~R$ 1,55/investigação** se
incluída toda a infraestrutura de produção e o carimbo ICP-Brasil. O sistema é
economicamente viável mesmo em escala de divisão inteira.

> Câmbio de referência: **US$ 1,00 = R$ 5,40** (premissa; ajustar conforme a data).

---

## 2. Metodologia e Premissas de Uso ("planned game")

Os volumes não estão fixados no TAP; foram derivados do caso de negócio (uma divisão de
inteligência) e modelados em três cenários para evidenciar a sensibilidade ao volume.

| Parâmetro | Baixo (piloto) | **Esperado** | Alto (expansão) |
|---|---|---|---|
| Investigadores ativos | 5 | **15** | 30 |
| Investigações / investigador / dia útil | 1,4 | **2** | 2,3 |
| Dias úteis / mês | 22 | **22** | 22 |
| **Investigações / mês** | **~150** | **~660** | **~1.500** |

**Consumo de recursos por investigação** (derivado de `RAG_ARCHITECTURE.md`,
`proxy-anonymity.md` e dos defaults em `.env.example`):

| Recurso | Quantidade por investigação | Observação |
|---|---|---|
| Fontes consultadas | 10 | DODF, DOU, Jusbrasil, Wikipedia, Google, LinkedIn, Facebook, Instagram, TikTok, Kwai |
| Tráfego via proxy | ~30–80 MB | Inclui páginas com browser headed; **proxy é tráfego ilimitado** ⇒ não escala custo |
| Tokens LLM (entrada) | ~20.000 | ~9 chamadas (até 5 explicações de post + ~3 de vínculo + 1 resumo), top-K=5 chunks/chamada |
| Tokens LLM (saída) | ~3.300 | `LLM_NUM_PREDICT=384` × 8 + `LLM_SUMMARY_NUM_PREDICT=192` |
| Carimbos do tempo (TSA) | ~12 | Screenshots de evidência (SHA-256 + RFC 3161) + dossiê final |

---

## 3. Inventário de Serviços (o que custa e o que não custa)

### 3.1 Serviços de custo zero (open-source, self-hosted)

Toda a stack abaixo roda em contêineres no próprio servidor — **sem licença e sem cobrança
por uso**; o custo está embutido na hospedagem (§4.2).

| Componente | Tecnologia | Papel |
|---|---|---|
| Frontend | React + TypeScript + Vite (Nginx) | Interface web |
| API / Backend | Python 3.12 + FastAPI | Orquestração, dossiê, RBAC |
| Fila / Mensageria | Redis 7 + Celery + Kafka | Tarefas assíncronas, notificações |
| Banco de metadados | PostgreSQL 16 | Metadados, auditoria, RBAC |
| Armazenamento de evidências | SeaweedFS (S3-compatível) | Screenshots, dossiês |
| Banco vetorial (RAG) | Qdrant | Busca semântica |
| NER / Embeddings | spaCy `pt_core_news_lg` + MiniLM | Extração de entidades — **rodam localmente** |
| Segredos | HashiCorp Vault | Rotação de chaves |
| SIEM | Wazuh (manager + indexer + dashboard) | Monitoramento de segurança |
| CI/CD | GitHub Actions + SonarCloud | Pipeline (tier gratuito — ver §4.4) |
| TLS | Let's Encrypt | Certificado gratuito |

### 3.2 Serviços que geram custo recorrente

| Serviço | Tipo de cobrança | Escala com volume? |
|---|---|---|
| Proxy residencial (proxy-cheap) | Assinatura fixa por IP | ❌ Não (tráfego ilimitado) |
| LLM (OpenRouter — mistral-small) | Por token (sob demanda) | ✅ Sim (linear, mas baixíssimo) |
| Hospedagem / VPS (produção) | Assinatura fixa | ❌ Não (até saturar o servidor) |
| Carimbo do tempo ICP-Brasil (produção) | Por carimbo emitido | ✅ Sim (item dominante) |

---

## 4. Detalhamento dos Custos

### 4.1 Proxy residencial — proxy-cheap (custo informado: US$ 3,00/mês)

O sistema usa **um IP residencial estático** da **proxy-cheap** (contratado na issue #198)
para anonimato operacional (RNF01) e para desbloquear os scrapers de redes sociais
(`RESIDENTIAL_PROXY_ENABLED=true`). Conforme `proxy-anonymity.md`, é um pool de **um único
IP** com rotação de User-Agent e *jitter* por requisição.

- **Custo:** **US$ 3,00/mês** (valor informado; o plano de IP estático residencial da
  proxy-cheap é anunciado a partir de **US$ 2,29/IP/mês** com **largura de banda ilimitada**).
- **Característica-chave para o custo:** tráfego **ilimitado** ⇒ o custo do proxy **não cresce
  com o número de investigações**. É um custo fixo.
- **Observação de escala:** com 1 IP, `WORKER_CONCURRENCY=2` (recomendação do doc) para não
  compor risco de ban. Aumentar o throughput exigiria IPs adicionais (~US$ 2–3/IP/mês cada).

| Item | Valor mensal |
|---|---|
| 1 × IP residencial estático (proxy-cheap) | **US$ 3,00** |

### 4.2 LLM — OpenRouter (`mistralai/mistral-small-2603`)

O módulo RAG usa o **OpenRouter** apenas para **gerar explicações em linguagem natural**
de vínculos e de conteúdo coletado (não decide a existência do vínculo). Modelo default:
`mistralai/mistral-small-2603` (Mistral Small 4). Embeddings e NER são **locais (custo zero)**.

**Preço OpenRouter (Mistral Small 4 / 2603):** US$ 0,15 / 1 M tokens de **entrada** e
US$ 0,60 / 1 M tokens de **saída**.

**Custo por investigação:**

| Componente | Cálculo | Custo |
|---|---|---|
| Entrada | ~20.000 tokens × US$ 0,15 / 1 M | US$ 0,0030 |
| Saída | ~3.300 tokens × US$ 0,60 / 1 M | US$ 0,0020 |
| **Total por investigação** | entrada + saída | **~US$ 0,005** |

**Custo mensal por cenário:**

| Cenário | Investigações/mês | Custo LLM/mês |
|---|---|---|
| Baixo | 150 | ~US$ 0,75 |
| **Esperado** | **660** | **~US$ 3,30** |
| Alto | 1.500 | ~US$ 7,50 |

> Mesmo no cenário alto, o LLM custa menos de **US$ 8/mês**. Se for desejável custo zero
> também aqui, o `LLM_PROVIDER` pode apontar para um modelo local (Ollama) — a arquitetura
> já é "OpenAI-compatible" e prioriza soberania de dados.

### 4.3 Carimbo do tempo (TSA) — FreeTSA (atual) vs. ICP-Brasil (produção)

A captura de evidências (RF04) aplica **SHA-256 + carimbo RFC 3161** a cada screenshot.
O código (`backend/src/icp/`) usa hoje o **FreeTSA** (`mock_tsa.py` / `icp_signature.py`),
que é **gratuito**. Para valor probatório pleno em juízo (CPP Art. 158-B), produção exigiria
uma **ACT homologada ICP-Brasil** (SERPRO, Safeweb, BRy, Certisign etc.), cobrada **por
carimbo emitido**.

| Configuração | Custo unitário | Carimbos/mês (esperado, ~12/inv. × 660) | Custo/mês |
|---|---|---|---|
| **FreeTSA** (atual) | US$ 0 | ~7.920 | **US$ 0** |
| **ICP-Brasil ACT** (produção) | ~R$ 0,10/carimbo¹ | ~7.920 | **~R$ 792 (~US$ 147)** |

> ¹ **Estimativa a cotar.** As ACTs vendem carimbos em lotes e o preço unitário cai com o
> volume; o valor por carimbo deve ser confirmado junto ao fornecedor (ex.: Loja SERPRO).
> Este é o **único custo que escala fortemente com o volume** e o principal driver do total
> de produção. Mitigações: carimbar apenas o **dossiê final** (1 carimbo/investigação em vez
> de ~12) reduz o custo em ~90 %; ou manter FreeTSA em ambientes não-probatórios.

### 4.4 Hospedagem / Infraestrutura

A stack é **pesada** (Wazuh indexer+dashboard, Kafka, Qdrant, PostgreSQL, SeaweedFS, Redis,
Vault, além de scrapers com Chromium *headed*). Estimativa de RAM agregada: **~24–32 GB**.

| Ambiente | Recurso | Custo/mês |
|---|---|---|
| **Atual** | Servidor de laboratório **kiriland.unb.br** (UnB) | **US$ 0** (institucional) |
| Produção (econômico) | Contabo VPS ~8 vCPU / 24 GB RAM | ~US$ 16 |
| **Produção (recomendado)** | **Hetzner CX52 — 16 vCPU / 32 GB / 320 GB** | **~€ 32,40 (~US$ 35 · ~R$ 190)** |

> Para alta disponibilidade do SIEM, o Wazuh indexer pode ser isolado em um segundo nó
> (~US$ 16–35/mês adicional). Não incluído no total base.

### 4.5 Itens acessórios

| Item | Custo/mês | Nota |
|---|---|---|
| GitHub Actions / SonarCloud | US$ 0 | Tier gratuito. A cota gratuita de Actions já estourou (CI vermelho); alternativa: **runner self-hosted no próprio VPS = US$ 0**, ou minutos extras / GitHub Team (~US$ 4/usuário) |
| Domínio (opcional) | ~US$ 1 | ~US$ 12/ano se domínio próprio; subdomínio UnB = US$ 0 |
| Certificado TLS | US$ 0 | Let's Encrypt |

---

## 5. Consolidação por Cenário

**Custo mensal total (US$)** — incluindo proxy fixo + LLM variável + infraestrutura:

| Cenário | Proxy | LLM | Hospedagem | TSA (ICP) | Acessórios | **Total/mês** |
|---|---|---|---|---|---|---|
| **Atual** (kiriland + FreeTSA) | 3,00 | 3,30 | 0,00 | 0,00 | 0,00 | **~US$ 6,30** |
| Produção — só dossiê carimbado | 3,00 | 3,30 | 35,00 | ~12,00² | 1,00 | **~US$ 54** |
| **Produção — evidência integral ICP** | 3,00 | 3,30 | 35,00 | ~147,00 | 1,00 | **~US$ 189** |

> ² Carimbando **1 carimbo por investigação** (somente o dossiê final): 660 × R$ 0,10 ≈
> R$ 66 ≈ US$ 12/mês. Recomendado como meio-termo custo × valor probatório.

**Custo por investigação (cenário esperado, 660/mês):**

| Configuração | Custo/investigação |
|---|---|
| Atual (proxy + LLM) | **< US$ 0,01 (~R$ 0,05)** |
| Produção (dossiê carimbado) | ~US$ 0,08 (~R$ 0,44) |
| Produção (evidência integral ICP) | ~US$ 0,29 (~R$ 1,55) |

Para referência, o TAP estima que cada investigação economiza **~7 h 45 min de trabalho
manual** — o custo de infraestrutura por investigação é **ordens de magnitude inferior** ao
custo-hora de um investigador.

---

## 6. Recomendações de Otimização

1. **Manter o proxy em 1 IP** enquanto `WORKER_CONCURRENCY=2` atender a demanda; só escalar
   IPs (custo linear) quando a fila acumular.
2. **LLM:** o custo é desprezível; se soberania total de dados for exigida, migrar para
   **Ollama local** (custo zero, já suportado pela arquitetura "OpenAI-compatible").
3. **Carimbo do tempo:** carimbar **apenas o dossiê final** em vez de cada screenshot reduz
   o maior custo variável em ~90 %, preservando a cadeia de custódia do documento entregue.
4. **CI/CD:** substituir os minutos pagos do GitHub Actions por um **runner self-hosted** no
   próprio VPS de produção (custo marginal zero) — resolve a cota estourada sem despesa.
5. **Hospedagem:** para o MVP/demonstração, **continuar no kiriland/UnB (US$ 0)**; o VPS
   só entra quando houver operação fora do ambiente acadêmico.

---

## 7. Premissas e Ressalvas

- Volumes de investigação são **estimativas de cenário** (o TAP não fixa metas de volume);
  ajustar conforme a alocação real da PCDF.
- Preços de terceiros coletados em **junho/2026** e sujeitos a variação; o carimbo ICP-Brasil
  **requer cotação formal** junto a uma ACT homologada.
- Câmbio assumido **US$ 1 = R$ 5,40**.
- Não foram considerados custos de pessoal, suporte, backup externo (off-site) ou serviço
  anti-CAPTCHA — este último previsto como risco (R04) no TAP mas **não implementado** hoje.
- O ambiente atual é de **homologação/demonstração** (kiriland), conforme escopo do TAP
  ("apenas staging/demonstração"); os custos de produção são projeções.

---

## 8. Fontes

- OpenRouter — preço Mistral Small (`mistralai/mistral-small-2603`):
  <https://openrouter.ai/mistralai/mistral-small-2603>
- proxy-cheap — proxies residenciais estáticos (preço e tráfego ilimitado):
  <https://www.proxy-cheap.com/pricing/static-residential-proxy>
- Hetzner Cloud — planos/preços (ajuste de 15/06/2026):
  <https://www.hetzner.com/pressroom/new-cx-plans/>
- Contabo — preços VPS: <https://contabo.com/en/vps/>
- SERPRO — Emissão de Carimbo de Tempo (ACT ICP-Brasil):
  <https://loja.serpro.gov.br/carimbodetempo>
- Documentação interna do projeto: `documentation/rag/RAG_ARCHITECTURE.md`,
  `documentation/secops/proxy-anonymity.md`, `documentation/TAP_Termo_de_Abertura_do_Projeto.md`,
  `.env.example`, `docker-compose.yml`.

---

*Documento elaborado em 27/06/2026 com base no estado verificável do repositório. Os valores
de terceiros são estimativas a partir de tabelas públicas vigentes e devem ser confirmados por
cotação no momento da contratação.*
