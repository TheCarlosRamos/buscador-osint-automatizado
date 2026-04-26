import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from analysis.inference import infer
from analysis.timeline import build
from audit.logger import log
from celery import Celery, chord
from core.aggregator import aggregate
from core.intent import parse_intent
from core.registry import register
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
    result_backend=f"redis://{redis_host}:6379/0",
)

# One queue per scraper enables independent horizontal scaling: a hot crawler
# (e.g. Google under load) can be scaled without spinning extra capacity for
# the others. The coordinator queue carries orchestrator + finalize.
app.conf.task_routes = {
    "osint.run_search": {"queue": "coordinator"},
    "osint.finalize": {"queue": "coordinator"},
    "scrapers.google": {"queue": "google"},
    "scrapers.instagram": {"queue": "instagram"},
    "scrapers.jusbrasil": {"queue": "jusbrasil"},
    "scrapers.dou": {"queue": "dou"},
    "scrapers.dodf": {"queue": "dodf"},
    "scrapers.wikipedia": {"queue": "wikipedia"},
    "scrapers.tiktok": {"queue": "tiktok"},
    "scrapers.kwai": {"queue": "kwai"},
    "scrapers.linkedin": {"queue": "linkedin"},
    "scrapers.facebook": {"queue": "facebook"},
}

SCRAPER_INSTANCES = {
    "google": GoogleScraper(),
    "instagram": InstagramScraper(),
    "jusbrasil": JusbrasilScraper(),
    "dou": DOUScraper(),
    "dodf": DODFScraper(),
    "wikipedia": WikipediaScraper(),
    "tiktok": TikTokScraper(),
    "kwai": KwaiScraper(),
    "linkedin": LinkedInScraper(),
    "facebook": FacebookScraper(),
}

for _scraper in SCRAPER_INSTANCES.values():
    register(_scraper)


def _execute_scraper(scraper, intent: dict, parent_task_id: str) -> dict:
    if intent["type"] not in scraper.supported_types:
        return {"scraper": scraper.name, "results": []}

    try:
        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(scraper.search, intent)
            try:
                results = future.result(timeout=20)
            except FutureTimeout:
                log({"action": "scraper_timeout", "scraper": scraper.name})
                return {"scraper": scraper.name, "results": []}

        for item in results[:1]:
            try:
                url = item.get("url", "")
                if url and not url.endswith("?") and "search" not in url.lower()[:40]:
                    item["evidence"] = capture(url, parent_task_id, scraper.name)
                else:
                    item["evidence"] = {"error": "url_is_search_page"}
                item["ts"] = int(time.time())
            except Exception as ex:
                item["evidence"] = {"error": str(ex)}

        return {"scraper": scraper.name, "results": results}
    except Exception as e:
        log({"action": "scraper_error", "scraper": scraper.name, "error": str(e)})
        return {"scraper": scraper.name, "results": []}


@app.task(name="scrapers.google")
def run_scraper_google(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["google"], intent, parent_task_id)


@app.task(name="scrapers.instagram")
def run_scraper_instagram(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["instagram"], intent, parent_task_id)


@app.task(name="scrapers.jusbrasil")
def run_scraper_jusbrasil(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["jusbrasil"], intent, parent_task_id)


@app.task(name="scrapers.dou")
def run_scraper_dou(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["dou"], intent, parent_task_id)


@app.task(name="scrapers.dodf")
def run_scraper_dodf(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["dodf"], intent, parent_task_id)


@app.task(name="scrapers.wikipedia")
def run_scraper_wikipedia(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["wikipedia"], intent, parent_task_id)


@app.task(name="scrapers.tiktok")
def run_scraper_tiktok(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["tiktok"], intent, parent_task_id)


@app.task(name="scrapers.kwai")
def run_scraper_kwai(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["kwai"], intent, parent_task_id)


@app.task(name="scrapers.linkedin")
def run_scraper_linkedin(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["linkedin"], intent, parent_task_id)


@app.task(name="scrapers.facebook")
def run_scraper_facebook(intent, parent_task_id):
    return _execute_scraper(SCRAPER_INSTANCES["facebook"], intent, parent_task_id)


SCRAPER_TASKS = {
    "google": run_scraper_google,
    "instagram": run_scraper_instagram,
    "jusbrasil": run_scraper_jusbrasil,
    "dou": run_scraper_dou,
    "dodf": run_scraper_dodf,
    "wikipedia": run_scraper_wikipedia,
    "tiktok": run_scraper_tiktok,
    "kwai": run_scraper_kwai,
    "linkedin": run_scraper_linkedin,
    "facebook": run_scraper_facebook,
}


@app.task(name="osint.finalize")
def finalize(scraper_outputs, query, intent, parent_task_id):
    results = {out["scraper"]: out["results"] for out in scraper_outputs}
    aggregated = aggregate(results)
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

    try:
        from pdf_service import gerar_pdf

        dossie_data = {
            "id": parent_task_id,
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

    # Cached under the orchestrator's task_id so /task/{task_id} keeps working
    # without API changes after the fan-out refactor.
    try:
        import redis

        r = redis.Redis(host=os.getenv("REDIS_HOST", "localhost"), port=6379, db=0)
        r.setex(f"task:{parent_task_id}", 3600, json.dumps(final_result))
    except Exception as e:
        print(f"Could not store in Redis: {e}")

    return final_result


@app.task(bind=True, name="osint.run_search")
def run_search(self, query: str, user_data: dict = None, search_type: str = None):
    intent = parse_intent(query, search_type)
    log({"action": "search_started", "query": query, "user": user_data, "intent": intent})

    parent_id = self.request.id or "local"

    eligible = [
        SCRAPER_TASKS[name].s(intent, parent_id)
        for name, scraper in SCRAPER_INSTANCES.items()
        if intent["type"] in scraper.supported_types
    ]

    if not eligible:
        return finalize.run([], query, intent, parent_id)

    callback = finalize.s(query=query, intent=intent, parent_task_id=parent_id)
    return self.replace(chord(eligible, callback))
