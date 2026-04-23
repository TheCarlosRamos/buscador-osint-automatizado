# Status do Projeto – Buscador OSINT PCDF

**Ultima atualizacao**: Abril 2026 | **Branch**: `feature/novos-scrapers`

---

## Funcionalidades Implementadas

### RF01 – Busca Multi-Entrada
- ✅ Nome
- ✅ CPF
- ✅ E-mail
- ✅ Telefone

O tipo de busca e selecionado via abas no frontend e enviado ao backend, sobrescrevendo a deteccao automatica.

---

### RF02 – Scrapers Ativos

| Scraper | Tipos | Tecnica | Status |
|---------|-------|---------|--------|
| Google | NAME, EMAIL, CPF, PHONE | Requests + BeautifulSoup | ✅ |
| Instagram | NAME, EMAIL | Requests (API publica) | ✅ |
| Jusbrasil | NAME, CPF | Requests + BeautifulSoup | ✅ |
| DOU | NAME, CPF | API oficial | ✅ |
| DODF | NAME, CPF | Scraping | ✅ |
| Wikipedia | NAME | API MediaWiki | ✅ |
| TikTok | NAME, EMAIL | JSON embutido + Playwright | ✅ |
| Kwai | NAME, EMAIL | API publica + Open Graph | ✅ |
| LinkedIn | NAME, EMAIL | JSON-LD + Playwright | ✅ |
| Facebook | NAME, EMAIL | DuckDuckGo HTML como proxy | ✅ |

---

### RF04 – Captura de Evidencias
- ✅ Screenshot via Playwright com `--no-sandbox`
- ✅ Hash SHA-256 para cadeia de custodia
- ✅ Volume Docker compartilhado (`evidence_vol`) entre worker e API
- ✅ API serve screenshots em `/evidence/{filename}`
- ✅ Frontend exibe miniatura com hash em cada card de resultado

---

### RF05 – Dossie PDF
- ✅ Geracao via ReportLab no endpoint `/investigacoes`

---

### RF06 – Grafo de Vinculos
- ✅ Grafo interativo no frontend (react-force-graph-2d)
- ✅ Neo4j para analise de relacionamentos
- ✅ Timeline de eventos

---

### RNF – Nao Funcionais

| Requisito | Status | Detalhe |
|-----------|--------|---------|
| RNF01 – Anonimato | ✅ | Tor SOCKS5 no docker-compose |
| RNF02 – Extensibilidade | ✅ | `register(Scraper())` no registry |
| RNF03 – Escalabilidade | ✅ | Celery + ThreadPoolExecutor 20s/scraper |
| RNF04 – Auditabilidade | ✅ | Logger + SHA-256 por evidencia |
| RNF05 – Resiliencia | ✅ | Timeout e fallback em todos os scrapers |

---

## Progresso Geral

**100% dos requisitos do escopo implementados.**

---

## Como Executar

```bash
# Subir todos os servicos (primeira vez ou apos mudancas)
docker-compose up --build

# Acessar
# Frontend:  http://localhost:3000
# API:       http://localhost:8000
# Neo4j:     http://localhost:7474
# MinIO:     http://localhost:9001
```

---

## Arquitetura

```
Frontend React (3000)
    |  Abas: Nome | CPF | E-mail | Telefone
    |
API FastAPI (8000)
    |  JWT Auth | /search | /task | /evidence
    |
Worker Celery
    |-- Google         --> resultados + screenshot
    |-- Instagram      --> resultados + screenshot
    |-- Jusbrasil      --> resultados + screenshot
    |-- DOU            --> resultados + screenshot
    |-- DODF           --> resultados + screenshot
    |-- Wikipedia      --> resultados + screenshot
    |-- TikTok         --> resultados + screenshot
    |-- Kwai           --> resultados + screenshot
    |-- LinkedIn       --> resultados + screenshot
    |-- Facebook       --> resultados + screenshot
    |
    +-- Redis (cache + result_backend)
    +-- evidence_vol (screenshots compartilhados com API)
    +-- Neo4j (grafo de vinculos)
    +-- MinIO (storage)
    +-- Tor (proxy SOCKS5)
```

---

## Proximos Passos (pos-escopo)

- Configurar proxy Tor para scrapers em producao
- Integrar com SIEM da PCDF
- Adicionar autenticacao multi-fator
- Implementar rotacao automatica de User-Agents
