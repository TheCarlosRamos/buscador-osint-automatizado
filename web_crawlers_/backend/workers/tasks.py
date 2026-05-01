# TODO(issue-#97): install the Wazuh agent in the worker Dockerfile (when one
# lands) so rules 100002 / 100003 actually fire in production. The backend
# container already has the agent — see backend/Dockerfile + entrypoint.sh.

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from analysis.inference import infer
from analysis.timeline import build
from audit.logger import log
from celery import Celery
from core.aggregator import aggregate
from core.intent import parse_intent
from core.registry import all_scrapers, register
from evidence.snapshot import capture
from scrapers.dodf.scraper import DODFScraper
from scrapers.dou.scraper import DOUScraper
from scrapers.facebook.scraper import FacebookScraper
from scrapers.google.scraper import GoogleScraper
from scrapers.instagram.scraper import InstagramScraper
from scrapers.jusbrasil.scraper import JusbrasilScraper
from scrapers.kwai.scraper import KwaiScraper
from scrapers.linkedin.scraper import LinkedInScraper
from scrapers.tiktok.scraper import TikTokScraper
from scrapers.wikipedia.scraper import WikipediaScraper

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
VECTOR_GRAPH_DIR = os.path.join(ROOT_DIR, "vector-graph-database")
if os.path.isdir(VECTOR_GRAPH_DIR) and VECTOR_GRAPH_DIR not in sys.path:
    sys.path.insert(0, VECTOR_GRAPH_DIR)

try:
    from vector_graph_database.integration import VectorGraphBridge
except ImportError:
    VectorGraphBridge = None

redis_host = os.getenv("REDIS_HOST", "localhost")
app = Celery(
    "osint",
    broker=f"redis://{redis_host}:6379/0",
    result_backend=f"redis://{redis_host}:6379/0",  # Fix Bug 3:
    # habilita consulta de status pelo Celery
)

register(GoogleScraper())  # ✅ HABILITADO - Com proxy Tor
register(InstagramScraper())
register(JusbrasilScraper())
register(DOUScraper())  # ✅ Diário Oficial da União
register(DODFScraper())  # ✅ Diário Oficial DF
register(WikipediaScraper())  # ✅ Wikipedia - API MediaWiki
register(TikTokScraper())  # ✅ TikTok - perfil público (bio, foto, seguidores)
register(KwaiScraper())  # ✅ Kwai - perfil público (bio, foto, seguidores)
register(LinkedInScraper())  # ✅ LinkedIn - perfil público (bio, headline, localização)
register(FacebookScraper())  # ✅ Facebook - pages públicas e perfis (bio, foto, seguidores)


def _format_results(result: dict) -> dict:
    """Normaliza resposta de busca para consumidores e testes."""
    result = result.copy()
    result.setdefault("metadata", {})
    result["metadata"].setdefault("cache_hit", True)
    return result


@app.task
def run_search(query: str, user_data: dict = None, search_type: str = None):
    intent = parse_intent(query, search_type)
    results = {}

    # Log de auditoria
    log({"action": "search_started", "query": query, "user": user_data, "intent": intent})

    scraper_timeout = 20  # segundos máximos por scraper

    for scraper in all_scrapers():
        try:
            if intent["type"] not in scraper.supported_types:
                print(f"Skipping scraper {scraper.name} for intent type {intent['type']}")
                continue

            print(f"Running scraper: {scraper.name}")

            # Executa com timeout para não travar a task inteira
            with ThreadPoolExecutor(max_workers=1) as ex:
                future = ex.submit(scraper.search, intent)
                try:
                    scraper_results = future.result(timeout=scraper_timeout)
                except FutureTimeout:
                    print(f"Scraper {scraper.name} TIMEOUT apos {scraper_timeout}s — pulando")
                    results[scraper.name] = []
                    continue

            print(f"Scraper {scraper.name} returned {len(scraper_results)} results")
            results[scraper.name] = scraper_results

            # Captura de evidências (RF04): screenshot do 1º resultado por scraper
            task_id = run_search.request.id or "local"
            for item in scraper_results[:1]:
                try:
                    url = item.get("url", "")
                    if url and not url.endswith("?") and "search" not in url.lower()[:40]:
                        item["evidence"] = capture(url, task_id, scraper.name)
                    else:
                        item["evidence"] = {"error": "url_is_search_page"}
                    item["ts"] = int(time.time())
                except Exception as ex:
                    print(f"Evidence capture error: {ex}")
                    item["evidence"] = {"error": str(ex)}

        except Exception as e:
            print(f"Scraper {scraper.name} error: {str(e)}")
            results[scraper.name] = []
            log({"action": "scraper_error", "scraper": scraper.name, "error": str(e)})

    aggregated = aggregate(results)

    # Análise de inteligência
    graph_data = infer(aggregated)
    timeline_data = build(aggregated)

    if VectorGraphBridge is not None:
        try:
            bridge = VectorGraphBridge()
            bridge.ingest_items(aggregated)
            bridge.export_graph(graph_data)
        except Exception as e:
            print(f"Vector-graph integration failed: {e}")

    log({"action": "search_completed", "query": query, "results_count": len(aggregated)})

    final_result = {"results": aggregated, "graph": graph_data, "timeline": timeline_data}

    # Gerar Dossiê PDF Automático (RF05)
    try:
        from pdf_service import gerar_pdf

        dossie_data = {
            "id": run_search.request.id,
            "query": query,
            "tipo": intent["type"],
            "total_achados": len(aggregated),
            "data": time.strftime("%d/%m/%Y %H:%M:%S"),
        }
        pdf_path = gerar_pdf(dossie_data)
        final_result["dossie_pdf"] = pdf_path
        print(f"Dossier generated: {pdf_path}")
    except Exception as e:
        print(f"PDF generation error: {e}")

    # Armazenar no Redis para cache
    try:
        import redis

        redis_host = os.getenv("REDIS_HOST", "localhost")
        r = redis.Redis(host=redis_host, port=6379, db=0)
        # Serializar como JSON
        r.setex(f"task:{run_search.request.id}", 3600, json.dumps(final_result))  # 1 hora expira
        print(f"Stored result in Redis for task {run_search.request.id}")
    except Exception as e:
        print(f"Could not store in Redis: {e}")

    return final_result
