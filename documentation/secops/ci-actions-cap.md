# CI temporarily disabled on pull requests

The `pull_request` triggers were removed from the two PR-time workflows
(`ci-quality.yml` and `frontend-e2e.yml`) on **2026-05-05** to stay under
the GitHub Actions spending cap. Push-to-`main` triggers stay enabled so
regressions still surface after merge — they just don't gate the PR.

The repository ruleset's required-status-checks rule was removed at the
same time so PRs aren't permanently blocked waiting on checks that no
longer fire. The 1-approval review requirement is **unchanged**.

## What still runs

| Trigger | Workflow | Effect |
|---|---|---|
| Push to `main` | `ci-quality.yml`, `frontend-e2e.yml` | Catches regressions on already-merged code. Low volume. |
| Manual `workflow_dispatch` | both | Run ad hoc against any branch when you want a sanity check. |

## Local checks to run before pushing

Until the cap resets, treat your machine as the gate. The same commands
CI used to run:

```bash
# Backend
cd backend
ruff check . --config ../documentation/secops/pyproject.toml
ruff format --check . --config ../documentation/secops/pyproject.toml
bandit -r src/ --severity-level medium --confidence-level medium
python -m pytest tests/unit/ -m unit --cov=src

# Frontend
cd frontend
npm run lint
npm run test:run
npm run build
npm run test:e2e            # macOS-only baselines; for Linux baselines see below
```

For Linux Playwright baselines (CI runs on Linux):

```bash
docker run --rm --ipc=host \
  -v "$(pwd)/frontend":/work -w /work \
  -e CI=1 \
  mcr.microsoft.com/playwright:v$(node -p "require('./frontend/node_modules/@playwright/test/package.json').version")-jammy \
  bash -c 'npm ci --no-audit --no-fund --silent && npx playwright test --update-snapshots --reporter=line'
```

## Revert recipe (when the cap resets)

1. **Re-enable the workflow triggers.** In each of the two files, replace
   the `workflow_dispatch:` placeholder with the original `pull_request`
   block. The previous block was:

   ```yaml
   pull_request:
     branches: ['**']
     # frontend-e2e.yml additionally had:
     paths:
       - 'frontend/**'
       - '.github/workflows/frontend-e2e.yml'
   ```

2. **Re-add the required status checks rule** to ruleset `15136087`:

   ```bash
   gh api -X POST repos/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/rulesets/15136087/rules \
     --input - <<'JSON'
   {
     "type": "required_status_checks",
     "parameters": {
       "strict_required_status_checks_policy": true,
       "do_not_enforce_on_create": false,
       "required_status_checks": [
         {"context": "Ruff Lint & Format Check"},
         {"context": "Bandit Security Scan"},
         {"context": "Safety Dependency Check"}
       ]
     }
   }
   JSON
   ```

   (Note: the rule was originally created via the GitHub UI; the JSON
   above mirrors what `gh api repos/.../rules/branches/main` returned
   before deletion.)
