# Smoke test — investigator workflow against live backend (#211)

This runbook walks the full **investigator workflow** end-to-end against a live `docker compose` stack: search dispatch, real-time progress, dossier generation + download, inquiry list, polling fallback, audit trail, and email notification. Run it before tagging a release that touches any of these paths.

The runbook closes #211 by giving the operator a deterministic checklist with **expected outputs at each step** so a deviation surfaces immediately.

## Pre-flight

```bash
git checkout main
git pull
docker compose up -d --build
docker compose ps
```

Wait until **all** services report `healthy` (or at least `running` for those without healthchecks):

| Service        | Expected `STATUS`                         |
|----------------|-------------------------------------------|
| `postgres`     | `healthy`                                 |
| `redis`        | `healthy`                                 |
| `kafka`        | `running` (no healthcheck)                |
| `minio`        | `healthy`                                 |
| `vault`        | `healthy` (or skip if Vault disabled)     |
| `api`          | `healthy` (FastAPI on :8000)              |
| `worker`       | `running`                                 |
| `beat`         | `running`                                 |
| `frontend`     | `running` (Vite preview on :4173)         |

If any container fails to come up: `docker compose logs <service>` and resolve before continuing — this runbook assumes a clean stack.

## Seeding

The bootstrap admin is created by `database/seed.py` automatically on `api` boot. **No `Inquiry` rows are seeded** (the implicit-create path #214 mints them on first use). If you want a clean walkthrough every time:

```bash
docker compose exec api python -m database.seed
docker compose exec postgres psql -U postgres -d osint -c "DELETE FROM inquiries;"
```

The DELETE cascades through `searches`, `dossiers`, `audit_logs`, and `notifications` via the existing FKs.

## Step 1 — Login

Open `http://localhost:4173/login`. Sign in as the bootstrap admin (credentials per `.env`). Expected:
- Redirect to `/` (dashboard).
- Sidebar shows **Nova Busca**, **Minhas Buscas**, **Inquéritos**, **Dossiês**.

## Step 2 — Submit a search against a brand-new inquiry

- Click **+ Nova busca** in the sidebar.
- Fill:
  - **Número do inquérito** — `9999/2026` (any well-formed code in the PCDF format `NNNN/AAAA` that does NOT exist yet).
  - **CPF** — `111.444.777-35` (a known-valid test CPF) **OR** type only a name to confirm the at-least-one rule.
- Click **Iniciar busca**.

Expected:
- Form submits without a 404 / red alert. Browser navigates to `/searches/<id>`.
- Page renders `Busca #<id>` with status badge **EM ANDAMENTO**.
- SSE indicator: green dot + "SSE conectado".

Verify backend:

```bash
docker compose exec postgres psql -U postgres -d osint -c \
  "SELECT id, code FROM inquiries ORDER BY id DESC LIMIT 1;"
```

Expected: the row you just minted exists.

```bash
docker compose exec postgres psql -U postgres -d osint -c \
  "SELECT action, actor FROM audit_logs ORDER BY id DESC LIMIT 5;"
```

Expected (newest first):
- `search.orchestrate.dispatch` — actor `user:1`
- `search.create` — actor `user:1`
- **`inquiry.create_implicit`** — actor `user:1`
- `searches.list_viewed` — actor `user:1` (if you'd browsed `/searches` previously)

## Step 3 — Real-time progress

Watch the page. As scrapers register and run, scraper cards should animate through PENDING → RUNNING → SUCCESS / FAILURE with result counts.

If the worker tier doesn't yet populate `task:<id>:status:<name>` Redis keys (gated on #21), the cards will surface from SSE events alone. Either way, the SSE indicator stays green.

Expected backend events (tail Kafka):

```bash
docker compose logs -f kafka 2>&1 | grep -E 'SEARCH|SCRAPER'
```

You should see, in order: `SEARCH_STARTED` → `SCRAPER_STARTED` (× N) → `SCRAPER_COMPLETED` / `SCRAPER_FAILED` (× N) → `SEARCH_COMPLETED`.

## Step 4 — SSE error injection (polling fallback)

Open browser DevTools → **Network**. Find the SSE request to `/api/events/stream?search_id=<id>` and **block the URL**. The page should:
- Flip the SSE indicator to amber + "Modo polling (5s)".
- Render an `<Alert>`: "Conexão em tempo real indisponível — atualizando a cada 5 segundos."
- Continue updating scraper cards via the polling fallback (`GET /api/searches/<id>/status` every 5s). Watch DevTools → Network → confirm the polls arrive.

Unblock the URL — the SSE indicator should **not** auto-recover (page reload is the recovery path). Document this trade-off in any release notes.

## Step 5 — Results + dossier generation

When the lifecycle reaches a terminal status (**Concluída** / **Concluída (parcial)** / **Falhou**), the page should reveal:

- **Resumo dos resultados** card with per-source counts + a total.
- **Geração do dossiê** card with a classification dropdown (default **Restrito**) + a gold "Gerar dossiê" button.

Click **Gerar dossiê**. Expected:
- API call: `POST /api/dossiers` returns 202.
- Card flips to "▣ Gerando dossiê... (estado: rascunho)".
- After ~5–15s (scrapers + PDF render time): card flips to "✓ Dossiê pronto" with a SHA-256 + Baixar dossiê button.

Click **Baixar dossiê**. Expected:
- API call: `GET /api/dossiers/<id>/pdf` returns a presigned MinIO URL.
- Browser navigates to the URL → PDF downloads.
- Open the PDF: confirm the inquiry code, search terms, and SHA-256 footer match what's in the API response.

Verify backend:

```bash
docker compose exec postgres psql -U postgres -d osint -c \
  "SELECT id, status, classification, sha256, size_bytes FROM dossiers ORDER BY id DESC LIMIT 1;"
```

Expected: status `FINAL`, non-null `sha256` (64 hex chars), `size_bytes > 0`.

```bash
docker compose exec postgres psql -U postgres -d osint -c \
  "SELECT action FROM audit_logs WHERE action LIKE 'dossier.%' ORDER BY id DESC LIMIT 5;"
```

Expected (newest first): `dossier.download` → `dossier.create` (or similar, depending on the dossier-router audit shape).

## Step 6 — Inquiry list drilldown

Click **Inquéritos** in the sidebar. Expected:
- Table renders with the new inquiry from Step 2 at the top (newest first).
- **Status** badge shows **Aberto**.
- **Agente responsável** shows **—** (implicit creates leave `responsible_agent_id` NULL).
- **Buscas** column shows `1`.

Click **Ver buscas** on that row. Expected:
- Navigates to `/searches?inquiry_number=<code>`.
- The list filters to just the one search you dispatched in Step 2.

## Step 7 — Email notification (#215)

The implicit-create branch in Step 2 enqueued a `Notification` row. Confirm:

```bash
docker compose exec postgres psql -U postgres -d osint -c \
  "SELECT id, recipient_user_id, notification_type, status, subject, sent_at, error
   FROM notifications ORDER BY id DESC LIMIT 1;"
```

Expected: one row, `notification_type='email'`. Status depends on SMTP config:
- **Production / staging** with real SMTP creds in Vault: row should flip to `status='sent'` with a populated `sent_at` within ~30s (the Beat dispatcher cadence).
- **Dev / CI** with empty SMTP host: row still flips to `status='sent'`, but `mail_log_only_dev` shows up in the api/worker logs:

```bash
docker compose logs api worker 2>&1 | grep mail_log_only_dev
```

Failure path: `status='failed'` with `error` populated. If you see this in production, check Vault has `osint/smtp` populated with a reachable host and that the institutional mail relay accepts connections from the worker's IP.

## Step 8 — Audit trail spot-check

```bash
docker compose exec postgres psql -U postgres -d osint -c \
  "SELECT action, actor, created_at FROM audit_logs ORDER BY id DESC LIMIT 15;"
```

For a clean smoke run you should see (newest first):
- `dossier.download` (Step 5)
- `dossiers.list_viewed` (if you browsed `/dossiers`)
- `inquiries.list_viewed` (Step 6)
- `searches.list_viewed` (any time you browsed `/searches`)
- `dossier.create` and the Celery audit chain (Step 5)
- `search.orchestrate.dispatch` (Step 2)
- `search.create` (Step 2)
- `inquiry.create_implicit` (Step 2)

LGPD spot-check on the implicit-create row's payload:

```bash
docker compose exec postgres psql -U postgres -d osint -c \
  "SELECT payload FROM audit_logs WHERE action = 'inquiry.create_implicit' ORDER BY id DESC LIMIT 1;"
```

Expected payload keys: `code`, `via`, `role`, `ip`, `user_agent`. **Must NOT include**: `cpf`, `cpf_last_4` (this is the orchestrator dispatch row's territory), search-criteria values, names.

## Teardown

```bash
docker compose down -v   # -v wipes the named volumes (postgres, minio, redis, kafka)
```

If you want to preserve the audit log for a post-run review, drop `-v` and the row history persists across the next `docker compose up`.

## Troubleshooting

| Symptom                                                | Likely cause                                                                 | First check                                                          |
|--------------------------------------------------------|------------------------------------------------------------------------------|----------------------------------------------------------------------|
| `POST /api/searches` returns 404                        | A regression unwound #214's auto-create                                       | `git log --oneline backend/src/orchestration/service.py` for #214    |
| SSE indicator stuck on amber after page reload          | Browser still has DevTools URL block enabled                                  | Lift the block, hard-reload                                          |
| Scraper cards never populate                            | Worker tier (#21) hasn't shipped + SSE consumer not wired                     | `docker compose logs worker`; check `web_crawlers_/` branch         |
| Dossier "Baixar" returns 410                            | MinIO purged the object before the user clicked                               | Re-generate via "Gerar dossiê"; presigned URL TTL is 5 min           |
| Notification stuck on `status='pending'` after 60s      | Beat task `dispatch_pending_emails` not registered or worker not running     | `docker compose logs beat \| grep dispatch_pending_emails`           |
| `mail_dispatch_failed` with `recipient_user_not_found`  | The notification row's `recipient_user_id` references a deleted user         | Should not happen in normal flow; investigate row creation timeline  |
