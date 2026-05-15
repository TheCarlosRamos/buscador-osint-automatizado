# PR-time CI is currently disabled for main

The `pull_request` triggers were removed from the two PR-time workflows
(`ci-quality.yml` and `frontend-e2e.yml`) on **2026-05-05** to stay under
the GitHub Actions spending cap.

On **2026-05-07**, `ci-quality.yml` was partially re-enabled for pull
requests that touch `workers/**`, `documentation/secops/**`, or
`.github/workflows/ci-quality.yml`.

On **2026-05-14**, `ci-quality.yml` was disabled again for pull requests
targeting `main`, because the project exceeded the GitHub Actions usage
limit and PR checks were failing for lack of quota. The workflow remains
available for pull requests targeting non-`main` branches.

Push-to-`main` triggers stay enabled so regressions still surface after
merge. `frontend-e2e.yml` remains push/manual only until the cap resets.

The repository ruleset's required-status-checks rule was removed at the
same time so PRs are not permanently blocked waiting on checks that no
longer fire. The 1-approval review requirement is **unchanged**.

## What still runs

| Trigger | Workflow | Effect |
|---|---|---|
| Pull request targeting non-`main` branches and touching `workers/**`, `documentation/secops/**`, or `.github/workflows/ci-quality.yml` | `ci-quality.yml` | Keeps PR-time coverage available away from `main` while the Actions cap is exhausted. |
| Push to `main` | `ci-quality.yml`, `frontend-e2e.yml` | Catches regressions on already-merged code. Low volume. |
| Manual `workflow_dispatch` | both | Run ad hoc against any branch when you want a sanity check. |

## Pre-commit gate

Install the local hook once per clone:

```bash
python3 -m pip install pre-commit
pre-commit install
```

Run every hook manually when needed:

```bash
pre-commit run --all-files
```

The pre-commit gate runs Ruff, Ruff format checks, Bandit, the workers
ProxyClient-only HTTP import gate, backend/workers unit tests, ESLint,
TypeScript type-check, and Vitest before accepting a commit.

## Local checks to run before pushing

Until the cap fully resets, treat your machine as the gate for areas that
still do not run on pull requests. The pre-commit hook covers the common
checks; the same commands CI used to run are listed below for manual
debugging:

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

1. **Broaden the workflow triggers back to full PR coverage.** Update the
   `pull_request` blocks in the two workflow files as follows:

   ```yaml
   # ci-quality.yml
   pull_request:
     branches: ['**']

   # frontend-e2e.yml
   pull_request:
     branches: ['**']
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
