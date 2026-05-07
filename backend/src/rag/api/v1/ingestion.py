from typing import Any

from celery.result import AsyncResult
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from src.rag.api.deps import require_role
from src.rag.workers.celery_app import celery_app

router = APIRouter(
    prefix="/ingestion",
    tags=["ingestion"],
    dependencies=[Depends(require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"))],
)


class IngestionRequest(BaseModel):
    alvo_id: str
    scrap_ids: list[str]
    inquiry_id: str


class IngestionStatusResponse(BaseModel):
    job_id: str
    status: str
    inquiry_id: str | None = None
    progress: dict[str, Any] | None = None
    result: dict[str, Any] | None = None


def enqueue_process_scraps(alvo_id: str, scrap_ids: list[str], inquiry_id: str):
    from src.rag.workers.tasks import process_scraps

    return process_scraps.delay(alvo_id, scrap_ids, inquiry_id)


@router.post(
    "/process",
    response_model=IngestionStatusResponse,
    dependencies=[Depends(require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"))],
)
async def start_ingestion(request: IngestionRequest):
    """
    Triggers the ingestion process for a list of scraps.
    """
    task = enqueue_process_scraps(request.alvo_id, request.scrap_ids, request.inquiry_id)
    return {"job_id": task.id, "status": "pending"}


@router.get(
    "/status/{job_id}",
    response_model=IngestionStatusResponse,
    dependencies=[Depends(require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"))],
)
async def get_ingestion_status(job_id: str):
    """
    Returns the status and progress of an ingestion job.
    """
    task_result = AsyncResult(job_id, app=celery_app)

    response = {
        "job_id": job_id,
        "status": task_result.status.lower(),
        "inquiry_id": None,
    }

    if task_result.status == "PROGRESS":
        response["progress"] = task_result.info
        if task_result.info:
            response["inquiry_id"] = task_result.info.get("inquiry_id")
    elif task_result.ready():
        if task_result.successful():
            response["result"] = task_result.result
            if response["result"]:
                response["inquiry_id"] = response["result"].get("inquiry_id")
                response["progress"] = {"current": 4, "total": 4, "stage": "COMPLETED"}
        else:
            response["status"] = "failed"
            response["result"] = {"error": str(task_result.result)}

    return response
