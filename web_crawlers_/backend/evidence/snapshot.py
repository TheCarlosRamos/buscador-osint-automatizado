import hashlib
import os
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

DEFAULT_EVIDENCE_DIR = Path(__file__).resolve().parents[1] / "evidence_files"
EVIDENCE_DIR = os.getenv("EVIDENCE_DIR", str(DEFAULT_EVIDENCE_DIR))


def capture(url: str, task_id: str = "unknown", scraper_name: str = "scraper") -> dict:
    """
    Captura screenshot de uma URL como evidência OSINT.
    Salva em EVIDENCE_DIR/{task_id}_{scraper_name}_{ts}.png
    Retorna dict com: url, file, hash, ts, evidence_url
    """
    os.makedirs(EVIDENCE_DIR, exist_ok=True)
    filename = f"{task_id}_{scraper_name}_{int(time.time())}.png"
    path = os.path.join(EVIDENCE_DIR, filename)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                ],
            )
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url, timeout=15000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            page.screenshot(path=path, full_page=False)
            browser.close()

        sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
        return {
            "url": url,
            "file": filename,
            "hash": sha,
            "ts": time.time(),
            "evidence_url": f"/evidence/{filename}",
        }
    except Exception as e:
        print(f"[snapshot] Erro ao capturar {url}: {e}")
        return {"url": url, "error": str(e), "ts": time.time()}
