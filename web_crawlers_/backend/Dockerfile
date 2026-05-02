# ============================================================
# Stage 1 — build-env: instala deps Python + baixa Chromium
# ============================================================
FROM python:3.11-slim AS build-env

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright

# Virtualenv isolado em /opt/venv: o stage de runtime copia apenas esse
# diretório, sem arrastar apt cache, ferramentas de build ou /root/.cache.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Browser do Playwright vai para PLAYWRIGHT_BROWSERS_PATH (também copiado
# para o runtime). Sem --with-deps: as libs apt são instaladas no stage 2.
RUN playwright install chromium


# ============================================================
# Stage 2 — runtime: imagem final, só com o que executa em prod
# ============================================================
FROM python:3.11-slim AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright

# Apenas as libs de runtime do Chromium (RF04 — Captura de Provas).
# Sem build-essential, sem apt cache, sem recommends.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libnss3 \
        libnspr4 \
        libatk1.0-0 \
        libatk-bridge2.0-0 \
        libcups2 \
        libdrm2 \
        libxkbcommon0 \
        libxcomposite1 \
        libxdamage1 \
        libxfixes3 \
        libxrandr2 \
        libgbm1 \
        libasound2 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build-env /opt/venv /opt/venv
COPY --from=build-env /opt/playwright /opt/playwright

COPY . .

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
