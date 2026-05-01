# Buscador OSINT Automatizado – PCDF

Sistema completo de inteligência em fontes abertas desenvolvido para a Polícia Civil do Distrito Federal.

## Arquitetura Implementada

### Backend (FastAPI + Python)
- **API Gateway**: FastAPI com autenticação JWT
- **Task Queue**: Redis + Celery para processamento assíncrono
- **Scrapers Modulares**: Google, Instagram, Jusbrasil, DOU, DODF, Wikipedia, TikTok, Kwai, LinkedIn, Facebook
- **Captura de Evidências**: Playwright para screenshots automáticos com hash SHA-256
- **Auditoria**: Logs detalhados com hash de integridade
- **Análise de Inteligência**: Inferência de vínculos e timeline
- **Storage**: Volume Docker compartilhado para evidências

### Frontend (React)
- Interface com identidade visual PCDF (preto e dourado)
- Abas de busca por tipo: Nome, CPF, E-mail, Telefone
- Visualização de grafos de vínculos (react-force-graph-2d)
- Exibição de resultados por fonte com miniatura de evidência capturada

### Infraestrutura
- **Docker Compose**: Orquestração de todos os serviços
- **Redis**: Fila de tarefas Celery e cache de resultados
- **MinIO**: Storage compatível com S3
- **Neo4j**: Banco de grafos para análise de vínculos
- **Tor**: Proxy SOCKS5 para anonimato operacional
- **evidence_vol**: Volume compartilhado entre API e worker para screenshots

## Requisitos Funcionais Implementados

✅ **RF01** - Busca Multi-Entrada (CPF, Nome, E-mail, Telefone)
✅ **RF02** - Agregador de Fontes (Google, Instagram, Jusbrasil, DOU, DODF, Wikipedia, TikTok, Kwai, LinkedIn, Facebook)
✅ **RF03** - Web Scraping/API com extração estruturada
✅ **RF04** - Captura de Evidência com screenshots automáticos (hash SHA-256)
✅ **RF05** - Geração de Dossiê PDF
✅ **RF06** - Inferência de Vínculos com análise de grafos

## Requisitos Não Funcionais Implementados

✅ **RNF01** - Anonimato operacional via proxy Tor (SOCKS5)
✅ **RNF02** - Arquitetura extensível por registry de scrapers
✅ **RNF03** - Escalabilidade com processamento assíncrono (Celery + ThreadPoolExecutor por scraper)
✅ **RNF04** - Auditoria interna completa com rastreabilidade
✅ **RNF05** - Resiliência com timeout por scraper e fallback automático

## Execução

```bash
# Iniciar todos os serviços
docker-compose up --build

# Acessar serviços
# Frontend:     http://localhost:3000
# API:          http://localhost:8000
# MinIO:        http://localhost:9001
# Neo4j:        http://localhost:7474
```

## Endpoints da API

| Método | Rota | Descrição |
|--------|------|-----------|
| `POST` | `/login` | Gera token JWT de desenvolvimento |
| `POST` | `/search` | Inicia busca OSINT (assíncrona via Celery) |
| `GET`  | `/task/{task_id}` | Consulta status e resultado da busca |
| `GET`  | `/evidence/{filename}` | Serve screenshot de evidência capturado pelo worker |
| `POST` | `/investigacoes` | Gera dossiê PDF |

## Scrapers Implementados

| Scraper | Tipos Suportados | Técnica |
|---------|-----------------|---------|
| Google | NAME, EMAIL, CPF, PHONE | Requests + BeautifulSoup |
| Instagram | NAME, EMAIL | Requests (API pública) |
| Jusbrasil | NAME, CPF | Requests + BeautifulSoup |
| DOU | NAME, CPF | API oficial Diário Oficial da União |
| DODF | NAME, CPF | Scraping Diário Oficial DF |
| Wikipedia | NAME | API MediaWiki |
| TikTok | NAME, EMAIL | Requests + JSON embutido na página |
| Kwai | NAME, EMAIL | API pública + Open Graph |
| LinkedIn | NAME, EMAIL | Requests + JSON-LD |
| Facebook | NAME, EMAIL | DuckDuckGo HTML como proxy de busca |

## Estrutura de Resposta

```json
{
  "results": [
    {
      "source": "tiktok",
      "display_name": "João Silva",
      "bio": "...",
      "followers": 1500,
      "url": "https://www.tiktok.com/@joaosilva",
      "evidence": {
        "file": "abc123_tiktok_1234567890.png",
        "hash": "sha256...",
        "evidence_url": "/evidence/abc123_tiktok_1234567890.png"
      }
    }
  ],
  "graph": { "nodes": [...], "edges": [...] },
  "timeline": [...]
}
```

## Segurança e Auditoria

- Logs de auditoria com hash SHA-256
- Autenticação JWT para controle de acesso
- Screenshots de evidência com hash de integridade verificável
- Rastreabilidade completa de todas as operações
- Timeout por scraper (20s) para evitar bloqueio da task

---

EPS 2026.1 – Grupo 26 | FCTE/UnB | Polícia Civil do Distrito Federal
