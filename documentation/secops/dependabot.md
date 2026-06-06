# Dependabot — version & security updates

`.github/dependabot.yml` keeps dependencies current and patches CVEs by
opening bump PRs automatically. It **complements** the detective tooling
already in the pipeline — Safety, Trivy, `npm audit`, Bandit **detect**
vulnerable deps; Dependabot **fixes** them.

## Coverage

| Ecosystem | Directories | Notes |
|-----------|-------------|-------|
| `pip` | `/backend`, `/workers`, `/shared`, `/documentation/secops` | one block per `pyproject.toml` |
| `npm` | `/frontend` | prod and dev deps grouped separately |
| `github-actions` | `/` | action versions across `.github/workflows` |

All blocks run on a **weekly** schedule and carry the `type:security` and
`epic:cicd` labels for routing.

**Docker** is intentionally **out of scope** for this first rollout (issue
#327 marked it optional). To add it later, append `package-ecosystem:
"docker"` blocks for `/backend`, `/workers`, `/frontend`. Caveat: the
`docker` ecosystem only scans the default `Dockerfile` per directory, so
`workers/Dockerfile.headed` would not be auto-covered (no filename option)
— bump it manually or keep it in sync with `workers/Dockerfile`.

### Noise control (grouping)

Each ecosystem groups **minor + patch** bumps into a single PR per week.
**Major** bumps still open as individual PRs so breaking changes get an
isolated review. `open-pull-requests-limit` caps concurrent PRs at 5.

## One-time repository enablement (manual, admin only)

The committed `dependabot.yml` drives **version updates**. **Security
updates** and **alerts** are separate repo settings that an admin enables
once:

**Settings → Code security and analysis →**
- enable **Dependabot alerts**
- enable **Dependabot security updates**

Without these, Dependabot opens scheduled version-update PRs but will not
fast-track out-of-band PRs for newly disclosed CVEs.

## Triaging Dependabot PRs

1. Each PR shows the changelog/release notes and the compatibility score.
2. CI on Dependabot PRs is subject to the **Actions usage cap** (see
   [`ci-actions-cap.md`](./ci-actions-cap.md)) — run checks locally or via
   `workflow_dispatch` if PR-time CI is paused.
3. Comment commands on the PR to steer Dependabot:
   - `@dependabot rebase` — rebase on the latest base branch
   - `@dependabot merge` — merge once CI passes
   - `@dependabot ignore this minor version` / `... this dependency`
4. For grouped PRs, review the full set together; a single failing member
   blocks the group — split with `@dependabot recreate` if needed.
