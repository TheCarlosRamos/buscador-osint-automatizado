import json
from typing import Any

import boto3
import structlog
from botocore.config import Config
from botocore.exceptions import ClientError

from src.rag.config import settings

logger = structlog.get_logger(__name__)


class SeaweedFSLoader:
    """Service to load scraps from SeaweedFS."""

    def __init__(self) -> None:
        self.s3_client = boto3.client(
            "s3",
            endpoint_url=settings.SEAWEEDFS_ENDPOINT_URL,
            aws_access_key_id=settings.SEAWEEDFS_ACCESS_KEY,
            aws_secret_access_key=settings.SEAWEEDFS_SECRET_KEY,
            region_name=settings.SEAWEEDFS_REGION_NAME,
            config=Config(s3={"addressing_style": "path"}),
        )
        self.bucket_name = settings.SEAWEEDFS_BUCKET_NAME

    def download_scrap(self, scrap_id: str) -> dict[str, Any] | None:
        """
        Downloads a single JSON scrap from SeaweedFS.
        """
        object_key = f"{scrap_id}.json"
        try:
            logger.info("loading_scrap", object_key=object_key)
            response = self.s3_client.get_object(Bucket=self.bucket_name, Key=object_key)
            content = response["Body"].read().decode("utf-8")
            return json.loads(content)
        except ClientError as e:
            logger.error("failed_to_download_scrap", object_key=object_key, error=str(e))
            return None
        except json.JSONDecodeError as e:
            logger.error("failed_to_parse_json", object_key=object_key, error=str(e))
            return None
        except Exception as e:  # noqa: BLE001
            logger.error("unexpected_error_loading", object_key=object_key, error=str(e))
            return None

    def load_scraps(self, scrap_ids: list[str]) -> list[dict[str, Any]]:
        """
        Downloads multiple scraps. Individual failures do not stop the process (RNF05).
        """
        scraps = []
        for scrap_id in scrap_ids:
            scrap_data = self.download_scrap(scrap_id)
            if scrap_data:
                scraps.append(scrap_data)

        return scraps
