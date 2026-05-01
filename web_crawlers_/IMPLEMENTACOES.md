# Implementacoes – Buscador OSINT PCDF

---

## Fase 1 – Infraestrutura Base e Scrapers Iniciais

### RF02 – Agregador de Fontes (Google, Instagram, Jusbrasil)

**Google Scraper**
- Retry automático com backoff exponencial (até 3 tentativas)
- Múltiplos User-Agents para evitar bloqueio
- Seletores CSS atualizados para o layout atual do Google
- Tratamento de erro 403 (CAPTCHA)
- Suporte a proxy/VPN via variável de ambiente `HTTP_PROXY`

**Instagram Scraper**
- Validação rigorosa de username (apenas caracteres válidos)
- Suporte a redirecionamentos (status 302)
- User-Agent mobile para maior compatibilidade
- Suporte a proxy/VPN

**Jusbrasil Scraper**
- Múltiplos seletores CSS com fallback automático
- Limite de 20 resultados para performance
- Classificação de tipo (jurisprudência vs processo)
- Suporte a proxy/VPN

### RNF01 – Anonimato Operacional
- Suporte a proxy HTTP/HTTPS em todos os scrapers
- Suporte a SOCKS5 (compatível com Tor)
- Configurável via variável de ambiente `HTTP_PROXY`

---

## Fase 2 – Expansão de Fontes e Correção de Bugs

### Novos Scrapers (branch `feature/novos-scrapers`)

**TikTok** (`scrapers/tiktok/scraper.py`)
- Extrai dados do JSON `__UNIVERSAL_DATA_FOR_REHYDRATION__` embutido na página
- Retorna: username, display_name, bio, foto, seguidores, following, likes, verificado, privado
- Fallback: Open Graph → Playwright
- Timeout HTTP: 6s | Candidatos de username: até 3

**Kwai** (`scrapers/kwai/scraper.py`)
- Tenta API pública REST primeiro (mais eficiente)
- Fallback para HTML + `window.__INITIAL_STATE__` (JSON embutido)
- Fallback final: Open Graph → Playwright
- Retorna: username, display_name, bio, foto, seguidores, following, likes, contagem de vídeos
- Timeout HTTP: 6s | Candidatos: até 3

**LinkedIn** (`scrapers/linkedin/scraper.py`)
- Extrai JSON-LD com suporte ao formato `@graph` (array de objetos)
- Trata `jobTitle` como string ou lista (une com " | ")
- Retorna: username, display_name, bio, headline, localização, foto, seguidores
- Fallback: Open Graph → Playwright
- Timeout HTTP: 6s | Candidatos: até 3

**Facebook** (`scrapers/facebook/scraper.py`)
- Usa DuckDuckGo HTML (`html.duckduckgo.com`) como proxy de busca pública
- Trata rate-limit HTTP 202 com retry após 3s
- Extrai perfis indexados publicamente (slug, display_name, bio, seguidores)
- Enriquecimento de foto via Playwright (opcional)
- Fallback: link de busca direta no Facebook
- Timeout HTTP: 6s | Máximo 3 perfis por busca

### DOU e DODF
- Scrapers para Diário Oficial da União e Diário Oficial do Distrito Federal

### Wikipedia
- Integração com API MediaWiki para busca por nome

### Correções de Bugs

| Bug | Causa | Correção |
|-----|-------|----------|
| Task sempre PENDING | Redis host diferente entre API (`redis`) e worker (`localhost`) | Ambos agora usam `REDIS_HOST` env ou `localhost` como default |
| Frontend timeout | Polling parava após 60s (20 tentativas × 3s) | Aumentado para 180s (60 tentativas × 3s) |
| Status sem result_backend | Celery sem `result_backend` configurado | Adicionado `result_backend=redis://...` no Celery |
| API crash no startup | Import top-level de `workers.tasks` falhava se imagem Docker desatualizada | Import movido para dentro da função `/search` (lazy import) |
| SyntaxError Python 3.11 | `f"...{x.replace('\"', '')}"` usa backslash em f-string | Pré-computado em variável fora do f-string |

---

## Fase 3 – Evidências, Abas de Busca e Redesign Visual

### RF04 – Captura de Evidências (revisada e funcional)

**`evidence/snapshot.py`**
- Captura screenshot via Playwright com flag `--no-sandbox` (obrigatório em Docker)
- Salva em `/app/evidence_files/{task_id}_{scraper}_{ts}.png`
- Retorna: `file`, `hash` (SHA-256), `ts`, `evidence_url` (rota servida pela API)

**`workers/tasks.py`**
- Captura 1 screenshot por scraper (primeiro resultado com URL válida)
- Ignora URLs de fallback (páginas de busca)
- Timeout de 20s por scraper via `ThreadPoolExecutor` para não travar a task

**`main.py`**
- Monta `/evidence/` como rota de arquivos estáticos (`StaticFiles`)
- Diretório: `/app/evidence_files/` (criado automaticamente)

**`docker-compose.yml`**
- Volume `evidence_vol` montado em `/app/evidence_files` tanto na `api` quanto no `worker`
- Worker grava, API serve — ambos acessam o mesmo volume

### RF01 – Busca por Tipo Explícito

**`api/schemas.py`**
- Campo `search_type: str | None` adicionado ao `SearchRequest`
- Valores aceitos: `CPF`, `EMAIL`, `PHONE`, `NAME`

**`core/intent.py`**
- `parse_intent(query, search_type=None)`: tipo explícito sobrescreve detecção automática

**Frontend – Abas de tipo de busca**
- 4 abas: Nome | CPF | E-mail | Telefone
- Cada aba tem placeholder e dica específicos
- Tipo selecionado é enviado ao backend no campo `search_type`

### Redesign Visual – Identidade PCDF

**Frontend (`frontend/src/App.jsx`)**
- Header preto com escudo PCDF em SVG e badge "Sistema OSINT"
- Barra de navegação dourada (#c8a84b) no estilo do site pcdf.df.gov.br
- Cards de resultado por fonte com cabeçalho preto e destaque dourado
- Exibição de evidência capturada (miniatura + hash SHA-256) em cada card
- Clicar na miniatura abre o screenshot em tamanho completo
- Rodapé institucional preto

---

## Tabela de Status dos Requisitos

| Requisito | Status | Implementacao |
|-----------|--------|---------------|
| RF01 – Busca Multi-Entrada | ✅ 100% | CPF, Nome, E-mail, Telefone com abas no frontend |
| RF02 – Agregador de Fontes | ✅ 100% | 10 scrapers: Google, Instagram, Jusbrasil, DOU, DODF, Wikipedia, TikTok, Kwai, LinkedIn, Facebook |
| RF03 – Web Scraping estruturado | ✅ 100% | JSON embutido, JSON-LD, Open Graph, HTML parsing |
| RF04 – Captura de Evidencias | ✅ 100% | Playwright + SHA-256 + volume compartilhado + exibicao no frontend |
| RF05 – Dossie PDF | ✅ 100% | ReportLab via endpoint `/investigacoes` |
| RF06 – Inferencia de Vinculos | ✅ 100% | Neo4j + grafo interativo no frontend |
| RNF01 – Anonimato | ✅ 100% | Tor SOCKS5 + proxy por scraper |
| RNF02 – Extensibilidade | ✅ 100% | Registry pattern: `register(Scraper())` |
| RNF03 – Escalabilidade | ✅ 100% | Celery + ThreadPoolExecutor por scraper |
| RNF04 – Auditabilidade | ✅ 100% | Logger + hash SHA-256 em cada evidencia |
| RNF05 – Resiliencia | ✅ 100% | Timeout 20s/scraper + fallback em todos scrapers |

---

## Testes Manuais

Script disponivel em `backend/tests/test_scrapers_manual.py`:

```bash
# Testar scraper especifico
python tests/test_scrapers_manual.py tiktok "Joao Silva"
python tests/test_scrapers_manual.py facebook "Joao Silva"
python tests/test_scrapers_manual.py linkedin "Joao Silva"
python tests/test_scrapers_manual.py kwai "Joao Silva"

# Testar todos
python tests/test_scrapers_manual.py all "Joao Silva"
```
