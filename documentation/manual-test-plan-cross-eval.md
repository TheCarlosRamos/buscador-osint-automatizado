# Plano de Teste Manual — Avaliação Cruzada (Issues #329–#338)

Branch: `fix/cross-eval-ut01-ut10`
Origem: Avaliação Cruzada Dupla 05 (UT-01 a UT-10), EPS 2026.1.

Este documento lista **o que validar manualmente** para cada correção. Cobre as 10
issues (#329 a #338, sendo #334 e #336 a mesma correção de "quatro olhos").

## Ambiente local

Stack normal (sem SIEM/RAG), conforme `SESSION_NOTES.md`:

```bash
docker compose up -d --build
# (opcional, para scrapers headed — Google/FB/IG/TikTok)
docker compose --profile headed up -d workers-headed
```

| Recurso | URL |
|---|---|
| Frontend | https://localhost:8443 (aceitar o certificado self-signed) |
| Backend API | http://localhost:8000 |
| API Docs (Swagger) | http://localhost:8000/docs |

| Perfil | Credenciais |
|---|---|
| Admin | `mauriciofozmmff44@gmail.com` / `ChangeMeDev123!` |
| Investigador de teste | `investigador@pcdf.gov.br` / `TestUser123!` |

> Para validar a segregação de funções (#334/#336) você precisa de **dois** usuários:
> um que cria a busca/dossiê e outro (de perfil ≥ INVESTIGATOR, e diferente do criador)
> que aprova. Crie um segundo investigador em **Gerenciar Usuários** se necessário.

---

## #329 (UT-01) — Validação de campos vazios no login

**Arquivo:** `frontend/src/auth/pages/LoginPage.tsx`

**Passos:**
1. Abrir a tela de login deslogado.
2. Clicar em **Entrar** com e-mail e senha **vazios**.
3. Preencher só o e-mail e clicar em **Entrar** de novo.

**Esperado:**
- Mensagem **"Preencha o e-mail e a senha antes de prosseguir."** aparece imediatamente.
- **Nenhuma** requisição `POST /auth/login` é disparada (confira na aba Network do DevTools — não deve haver chamada nem log de acesso negado).
- A mensagem "Credenciais inválidas" **não** aparece para campos vazios.
- Com e-mail e senha preenchidos corretamente, o login segue normal.

---

## #330 (UT-02) — Dropdown de inquérito fecha ao clicar fora / Esc

**Arquivo:** `frontend/src/searches/components/SearchForm.tsx`

**Pré-condição:** já existir ao menos 1 inquérito (para o ícone de listagem aparecer).

**Passos:**
1. **Nova Busca** → clicar no ícone de **listagem de inquéritos** (abre o dropdown).
2. Clicar em qualquer campo/área fora do dropdown.
3. Reabrir o dropdown e pressionar **Esc**.

**Esperado:**
- O dropdown **fecha** ao clicar fora.
- O dropdown **fecha** ao pressionar **Esc**.
- Selecionar um item ainda preenche o campo e fecha o dropdown (comportamento antigo preservado).

---

## #331 (UT-03) — SSE reconecta com token renovado

**Arquivo:** `frontend/src/lib/useEventStream.ts`

> Verificação por inspeção de comportamento; sem teste automatizado (o hook só é
> testável no branch mock). Para exercitar o caminho real é preciso uma sessão longa.

**Passos:**
1. Iniciar uma busca e permanecer na **tela de progresso**.
2. Forçar uma queda da conexão SSE (ex.: parar e religar o backend, ou esperar a
   rotação do access token ~15 min em sessão longa).

**Esperado:**
- Após o erro, a stream é **reaberta automaticamente** (~3 s depois) lendo o token
  **atual** do `tokenStore` — o progresso volta a atualizar sem F5.
- Antes: a stream caía silenciosamente em 401 e só o polling-fallback de 5 s seguia.
- Ao sair da tela, não há reconexões pendentes (timer é limpo no unmount).

---

## #332 (UT-04) — Filtros de "Minhas Buscas" consistentes

**Arquivo:** `frontend/src/searches/MinhasBuscasPage.tsx`

**Mudança:** todos os filtros (datas, número do inquérito, status) agora aplicam-se
**somente** ao clicar em **Aplicar filtros** — comportamento uniforme. (Antes, as
datas aplicavam no `onChange` e os demais no botão.)

**Passos:**
1. Abrir **Minhas Buscas**.
2. Alterar **apenas Data início** e observar a lista **sem** clicar em Aplicar filtros.
3. Preencher data final + status e clicar em **Aplicar filtros**.
4. Clicar em **Limpar filtros**.

**Esperado:**
- Mudar a data **não** dispara requisição até clicar em **Aplicar filtros**
  (Network não deve mostrar `GET /searches` a cada mudança de data).
- Ao aplicar, a lista filtra por todos os campos de uma vez.
- Limpar filtros zera os campos e a lista.

---

## #333 (UT-05) — Polling de aprovação é encerrado ao sair da tela

**Arquivo:** `frontend/src/dossiers/DossierDetailPage.tsx` (`handleConfirmApprove`)

**Passos:**
1. Abrir um dossiê concluído, clicar em **Aprovar** → **Confirmar aprovação**.
2. **Imediatamente** navegar para outra tela (ex.: Minhas Buscas) antes do SHA-256 mudar.
3. Observar o console e a aba Network do navegador.

**Esperado:**
- As chamadas `GET /dossiers/:id` (a cada 4 s) **param** após a navegação.
- **Sem** o warning `Can't perform a React state update on an unmounted component`.

---

## #334 / #336 (UT-06 / UT-08) — Princípio dos quatro olhos na aprovação

**Arquivo:** `backend/src/dossier/router.py` (`approve_dossier_endpoint`)

**Mudança:** o agente que **criou** a busca/dossiê **não pode** aprová-lo. A tentativa
retorna **403 `self_approval_forbidden`** e grava `dossier.self_approval_denied` na trilha de auditoria.

**Passos (auto-aprovação — deve ser BLOQUEADA):**
1. Logar como **Investigador A**, criar uma busca e gerar o dossiê.
2. Como o **mesmo** Investigador A, tentar **Aprovar** o dossiê.

**Esperado:**
- A aprovação é **recusada** (erro 403). Na UI aparece o alerta de erro de aprovação.
- Um registro `dossier.self_approval_denied` aparece no **Audit Log** (filtrar por ação).

**Passos (aprovação por outro agente — deve FUNCIONAR):**
3. Logar como **Investigador B** (ou Supervisor/Admin, ≠ criador, com permissão de ver o dossiê).
4. Aprovar o dossiê de A.

**Esperado:**
- Aprovação aceita; status muda para **aprovado**; PDF regenerado com carimbo "APROVADO".

> Validação rápida via API (Swagger `/docs`): autenticado como o **criador**,
> `POST /api/searches/{search_id}/dossiers/{dossier_id}/approve` → **403** `self_approval_forbidden`.

---

## #335 (UT-07) — Download do PDF não é bloqueado por popup-blocker

**Arquivo:** `frontend/src/dossiers/DossierDetailPage.tsx` (`handleDownloadClick`)

**Mudança:** o download passou de `window.open(blobUrl)` (após `await`, bloqueado como
popup) para um clique em `<a download>` — funciona mesmo com bloqueador de popup ativo.

**Passos:**
1. Ativar o bloqueador de popups nativo do navegador.
2. Abrir um dossiê com PDF gerado → **Baixar PDF**.
3. Repetir em "Histórico de Versões" (botão Baixar PDF de uma versão).

**Esperado:**
- O PDF é **baixado** (nome `dossier-<inquerito>.pdf`), sem janela bloqueada silenciosamente.
- Em erro (403/404/410) a mensagem específica continua aparecendo.

---

## #337 (UT-09) — Indicador de anonimização na Saúde dos Scrapers

**Arquivos:** `backend/src/scrapers/router.py`, `schemas.py`, `frontend/src/admin/ScrapersHealthPage.tsx`

**Decisão de escopo:** **não** alteramos o default de `ANONYMITY_REQUIRED` para `true`,
porque o provedor de proxy ainda não está provisionado (issue **#198** em aberto) e
ligar fail-closed deixaria **todos** os scrapers sem coletar no kiriland. Em vez disso,
o painel agora **avisa** quando as requisições podem sair **sem proxy** — atacando a
queixa central ("o painel não distingue ativo-com-proxy de ativo-sem-proxy").

A API `GET /api/scrapers/health` expõe `anonymity_required` e `proxy_pool_configured`
(lidos do ambiente do backend; `proxy_pool_configured` é inferido de `PROXY_POOL_URLS`).
Como o proxy é usado pelos **workers**, o `docker-compose.yml` agora também passa
`PROXY_POOL_URLS` e `ANONYMITY_REQUIRED` ao serviço **backend** (apenas para o indicador
refletir a config real — o backend não usa o proxy). Sem isso, o backend reportaria
"sem proxy" mesmo com os workers anonimizados (falso-positivo).

**Passos:**
1. Logar como **Admin** → **Saúde dos Scrapers** (sem `PROXY_POOL_URLS` no ambiente).
2. Observar o topo do painel.
3. (Opcional) Definir `PROXY_POOL_URLS=...` no `.env`, `docker compose up -d` e recarregar.

**Esperado:**
- Sem proxy e `ANONYMITY_REQUIRED` desligado → **banner vermelho**: "as requisições podem
  sair sem proxy, expondo o IP da infraestrutura".
- Sem proxy e `ANONYMITY_REQUIRED=true` → **banner amarelo**: fail-closed (scrapers não coletam).
- Com `PROXY_POOL_URLS` configurado → **sem banner**.

---

## #338 (UT-10) — Verificação de cadeia de auditoria com filtro por ator

**Arquivos:** `backend/src/audit/router.py`, `backend/src/audit/hash_chain.py`

**Mudança:** quando a verificação é filtrada por **ator**, o conjunto de linhas é
esparso (intercalado com outros atores). Antes, o verificador encadeava `prev_hash`
entre linhas filtradas e retornava **falso "cadeia adulterada"**. Agora cada linha é
verificada contra o `row_hash` do seu **predecessor global real** (`verify_rows_with_anchors`),
validando integridade de conteúdo e o elo com a cadeia global.

**Passos:**
1. Gerar atividade de **vários** atores (login + buscas + dossiês com 2 usuários).
2. **Audit Log** → acionar **Verificar cadeia** com o filtro de **ator** preenchido.
3. Repetir **sem** filtro de ator (verificação global).

**Esperado:**
- Com filtro por ator e **sem** adulteração no banco → `is_valid: true` (antes dava falso-negativo).
- Verificação global continua `is_valid: true`.
- Se alguma linha for realmente adulterada no banco, a verificação detecta (`is_valid: false`).

> Validação via API (Swagger): `POST /api/audit-logs/verify-chain` com `{ "actor": "user:<id>" }`
> como SUPERVISOR/ADMIN → deve retornar `is_valid: true` num banco íntegro.

---

## Resumo de verificação automatizada já executada

- **Frontend:** `npm run type-check` ✅ · `npm run lint` (0 erros) ✅ ·
  `npm run test:run` ✅ (apenas 1 falha **pré-existente** em `DossierGenerationPanel.test.tsx`, não relacionada a estas mudanças).
  Testes novos/atualizados: LoginPage (#329), SearchForm (#330), DossierDetailPage download (#335), ScrapersHealthPage (#337).
- **Backend:** `pytest tests/unit` nas áreas afetadas ✅ —
  `test_audit_hash_chain` (novos casos #338), `test_dossier_router` (novo `TestApproveDossierFourEyes` #334/#336),
  `test_audit_router`, `test_scrapers_router`. Ruff limpo nos arquivos alterados.
</content>
