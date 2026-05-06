# Workers — Buscador OSINT scraper tier

Scraper plugins live here. Each plugin registers itself via the
`@scraper_plugin` decorator (see `workers/shared/registry.py`) and is
dispatched by the orchestrator via `celery_app.send_task` after the
backend's `Source` table has been populated on worker boot (see #197).

## Local setup

The workers package has its own Python deps (Celery, BeautifulSoup4,
httpx, etc.) declared in `workers/pyproject.toml`. Set them up before
running the workers' test suite:

```bash
cd workers
uv pip install -e '.[dev]'

# Verify the setup is clean
python -m pytest tests/unit -m unit --no-cov -q
```

CI runs the same install via `astral-sh/setup-uv@v5` + `uv pip install
--system ".[dev]"`; see `.github/workflows/ci-quality.yml:workers-tests`.

## Tests

- Unit tests live under `workers/tests/unit/`. They mock HTTP traffic
  via `MagicMock` on `ProxyClient` and don't need a Redis broker.
- Tests that exercise real HTML parsing call `pytest.importorskip("bs4")`
  so they skip cleanly when `beautifulsoup4` isn't installed in the
  active venv (typical local-dev state without `uv pip install`).
  Empty-input short-circuits run unconditionally because every scraper
  short-circuits before importing bs4.

## Boot

Boot a worker against a running Redis broker:

```bash
celery -A workers.celery_app worker -Q scrapers --loglevel=info
```

Browser-fallback plugins (`needs_browser=True`) need the Playwright
image — boot a separate worker against `-Q scrapers-headed` from the
`Dockerfile.headed` image with the `[headed]` extra installed.
