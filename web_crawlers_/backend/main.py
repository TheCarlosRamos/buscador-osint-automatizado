import json
import os
import threading
import time
from pathlib import Path
from typing import Annotated

import jwt
from api.schemas import SearchRequest
from auth import SECRET, get_current_user
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from models import Investigacao
from pdf_service import gerar_pdf

app = FastAPI(title="OSINT Automatizado – PCDF")
_search_cache_lock = threading.Lock()
_pending_search_cache_keys: set[str] = set()

# Servir screenshots de evidências capturadas pelos workers
_default_evidence_dir = Path(__file__).resolve().parent / "evidence_files"
_evidence_dir = os.getenv("EVIDENCE_DIR", str(_default_evidence_dir))
os.makedirs(_evidence_dir, exist_ok=True)
app.mount("/evidence", StaticFiles(directory=_evidence_dir), name="evidence")

# Adicionar middleware CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Frontend URL
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/")
def root():
    return {"message": "OSINT PCDF API", "version": "1.0.0"}


@app.post("/login")
def login():
    """Endpoint para gerar token de desenvolvimento"""
    payload = {
        "sub": "pcdf_user",
        "name": "Usuário PCDF",
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,  # 1 hora
    }
    token = jwt.encode(payload, SECRET, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer"}


@app.post("/search")
def search(req: SearchRequest, user: Annotated[dict, Depends(get_current_user)]):
    from core.cache import cache
    from core.intent import parse_intent
    from workers.tasks import run_search  # import lazy — API sobe mesmo se scrapers falharem

    intent = parse_intent(req.query, req.search_type)
    cached = cache.get(intent)
    if cached:
        return {"task_id": cached.get("task_id"), "cached": True, "user": user}

    task = run_search.delay(req.query, user, req.search_type)
    cache_key = cache._generate_cache_key(intent)
    with _search_cache_lock:
        if cache_key not in _pending_search_cache_keys:
            _pending_search_cache_keys.add(cache_key)
            cache.set(intent, {"task_id": task.id, "status": "PENDING"}, ttl_minutes=5)
    return {"task_id": task.id, "user": user}


@app.post("/investigacoes")
def criar(inv: Investigacao, user: Annotated[dict, Depends(get_current_user)]):
    pdf = gerar_pdf(inv.dict())
    return {"status": "ok", "pdf": pdf, "user": user}


@app.get("/task/{task_id}")
def get_task_status(task_id: str):
    # Fix Bug 1: usar o mesmo default do tasks.py ('localhost')
    redis_host = os.getenv("REDIS_HOST", "localhost")

    # Estratégia 1: resultado já gravado manualmente no Redis pelo worker
    try:
        import redis as redis_lib

        r = redis_lib.Redis(host=redis_host, port=6379, db=0, socket_connect_timeout=2)
        cached = r.get(f"task:{task_id}")
        if cached:
            return {
                "task_id": task_id,
                "status": "SUCCESS",
                "result": json.loads(cached.decode("utf-8")),
            }
    except Exception as e:
        print(f"[task status] Redis manual lookup error: {e}")

    # Estratégia 2: Fix Bug 3 — consulta o status nativo do Celery (result_backend)
    try:
        from celery.result import AsyncResult
        from workers.tasks import app as celery_app

        res = AsyncResult(task_id, app=celery_app)

        if res.state == "SUCCESS":
            result_data = res.result if isinstance(res.result, dict) else {}
            # Grava no Redis para próximas consultas serem mais rápidas
            try:
                import redis as redis_lib

                r = redis_lib.Redis(host=redis_host, port=6379, db=0, socket_connect_timeout=2)
                r.setex(f"task:{task_id}", 3600, json.dumps(result_data))
            except Exception as e:
                import logging

                logging.warning(f"Failed to cache result in Redis: {e}")
            return {"task_id": task_id, "status": "SUCCESS", "result": result_data}

        if res.state == "FAILURE":
            return {"task_id": task_id, "status": "ERROR", "error": str(res.result)}

        # PENDING ou STARTED — ainda processando
        return {"task_id": task_id, "status": res.state}

    except Exception as e:
        print(f"[task status] Celery AsyncResult error: {e}")

    return {"task_id": task_id, "status": "PENDING"}


@app.get("/tasks")
def list_tasks():
    """Listar todas as tasks para debug"""
    # Esta é uma função de debug - em produção remover
    return {"message": "Endpoint para debug de tasks"}


@app.get("/debug")
def debug_simple():
    """Debug simples"""
    return {"message": "debug working", "scrapers": ["google", "instagram", "jusbrasil"]}


@app.get("/debug/scrapers")
def debug_scrapers():
    """Testar scrapers individualmente"""
    from core.intent import parse_intent
    from core.registry import all_scrapers

    test_query = "gabrielmod342@gmail.com"
    intent = parse_intent(test_query)

    results = {}
    for scraper in all_scrapers():
        try:
            scraper_results = scraper.search(intent)
            results[scraper.name] = {
                "status": "success",
                "count": len(scraper_results),
                "data": scraper_results[:2],  # Primeiros 2 resultados
            }
        except Exception as e:
            results[scraper.name] = {"status": "error", "error": str(e)}

    return {"query": test_query, "scrapers": results}
