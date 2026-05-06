from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from src.main import app

client = TestClient(app)


@patch("src.rag.api.v1.ingestion.process_scraps.delay")
def test_start_ingestion(mock_delay):
    mock_task = MagicMock()
    mock_task.id = "mock_job_id"
    mock_delay.return_value = mock_task

    payload = {
        "alvo_id": "target_123",
        "scrap_ids": ["s1", "s2"],
        "inquiry_id": "inq_456",
    }

    response = client.post("/api/v1/ingestion/process", json=payload)

    assert response.status_code == 200
    assert response.json()["job_id"] == "mock_job_id"
    assert response.json()["status"] == "pending"
    mock_delay.assert_called_once_with("target_123", ["s1", "s2"], "inq_456")


@patch("src.rag.api.v1.ingestion.AsyncResult")
def test_get_ingestion_status_progress(mock_async_result):
    mock_result = MagicMock()
    mock_result.status = "PROGRESS"
    mock_result.info = {
        "current": 1,
        "total": 3,
        "stage": "CHUNKING",
        "inquiry_id": "inq_456",
    }
    mock_async_result.return_value = mock_result

    response = client.get("/api/v1/ingestion/status/some_job_id")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "progress"
    assert data["progress"]["stage"] == "CHUNKING"
    assert data["inquiry_id"] == "inq_456"


@patch("src.rag.api.v1.ingestion.AsyncResult")
def test_get_ingestion_status_completed(mock_async_result):
    mock_result = MagicMock()
    mock_result.status = "SUCCESS"
    mock_result.ready.return_value = True
    mock_result.successful.return_value = True
    mock_result.result = {"total_scraps": 2, "inquiry_id": "inq_456"}
    mock_async_result.return_value = mock_result

    response = client.get("/api/v1/ingestion/status/some_job_id")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["result"]["total_scraps"] == 2
    assert data["inquiry_id"] == "inq_456"
    assert data["progress"]["stage"] == "COMPLETED"
