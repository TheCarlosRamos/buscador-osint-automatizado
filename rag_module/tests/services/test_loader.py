import json
from unittest.mock import MagicMock, patch

from src.services.ingestion.loader import MinIOLoader


@patch("src.services.ingestion.loader.boto3.client")
def test_download_scrap_success(mock_boto):
    mock_minio = MagicMock()
    mock_boto.return_value = mock_minio

    mock_body = MagicMock()
    mock_body.read.return_value = json.dumps({"text": "test content", "fonte": "test"}).encode("utf-8")
    mock_minio.get_object.return_value = {"Body": mock_body}

    loader = MinIOLoader()
    result = loader.download_scrap("scrap_1")

    assert result == {"text": "test content", "fonte": "test"}
    mock_minio.get_object.assert_called_once_with(Bucket="scraps", Key="scrap_1.json")


@patch("src.services.ingestion.loader.boto3.client")
def test_download_scrap_failure(mock_boto):
    mock_minio = MagicMock()
    mock_boto.return_value = mock_minio
    mock_minio.get_object.side_effect = Exception("MinIO error")

    loader = MinIOLoader()
    result = loader.download_scrap("scrap_fail")

    assert result is None


@patch("src.services.ingestion.loader.boto3.client")
def test_load_scraps(mock_boto):
    mock_minio = MagicMock()
    mock_boto.return_value = mock_minio

    mock_body = MagicMock()
    mock_body.read.return_value = json.dumps({"text": "content"}).encode("utf-8")
    mock_minio.get_object.return_value = {"Body": mock_body}

    loader = MinIOLoader()
    results = loader.load_scraps(["s1", "s2"])

    assert len(results) == 2
    assert mock_minio.get_object.call_count == 2


@patch("src.services.ingestion.loader.boto3.client")
def test_download_scrap_client_error(mock_boto):
    from botocore.exceptions import ClientError

    mock_minio = MagicMock()
    mock_boto.return_value = mock_minio

    mock_minio.get_object.side_effect = ClientError(
        {"Error": {"Code": "NoSuchKey", "Message": "Object not found"}}, "GetObject"
    )

    loader = MinIOLoader()
    result = loader.download_scrap("non_existent")
    assert result is None


@patch("src.services.ingestion.loader.boto3.client")
def test_download_scrap_json_error(mock_boto):
    mock_minio = MagicMock()
    mock_boto.return_value = mock_minio

    mock_body = MagicMock()
    mock_body.read.return_value = b"invalid json {"
    mock_minio.get_object.return_value = {"Body": mock_body}

    loader = MinIOLoader()
    result = loader.download_scrap("malformed_scrap")
    assert result is None


@patch("src.services.ingestion.loader.boto3.client")
def test_load_scraps_partial_failure(mock_boto):
    from botocore.exceptions import ClientError

    mock_minio = MagicMock()
    mock_boto.return_value = mock_minio

    def side_effect(Bucket, Key):  # noqa: N803
        if Key == "ok.json":
            mock_body = MagicMock()
            mock_body.read.return_value = json.dumps({"text": "ok"}).encode()
            return {"Body": mock_body}
        raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")

    mock_minio.get_object.side_effect = side_effect

    loader = MinIOLoader()
    results = loader.load_scraps(["ok", "fail"])

    assert len(results) == 1
    assert results[0]["text"] == "ok"
