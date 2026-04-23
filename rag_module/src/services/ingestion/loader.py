import json
from typing import Any

import boto3
from botocore.exceptions import ClientError
from loguru import logger

from src.config import settings


class MinIOLoader:
    def __init__(self):
        self.s3_client = boto3.client(
            "s3",
            endpoint_url=settings.MINIO_ENDPOINT_URL,
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
            region_name=settings.MINIO_REGION_NAME,
        )
        self.bucket_name = settings.MINIO_BUCKET_NAME

    def download_scrap(self, scrap_id: str) -> dict[str, Any] | None:
        """
        Downloads a single JSON scrap from MinIO.
        """
        object_key = f"{scrap_id}.json"
        try:
            logger.info(f"[INGESTION] Loading scrap: {object_key}")
            response = self.s3_client.get_object(Bucket=self.bucket_name, Key=object_key)
            content = response["Body"].read().decode("utf-8")
            return json.loads(content)
        except ClientError as e:
            logger.error(f"[INGESTION] Failed to download {object_key}: {e}")
            return None
        except json.JSONDecodeError as e:
            logger.error(f"[INGESTION] Failed to parse JSON for {object_key}: {e}")
            return None
        except Exception as e:
            logger.error(f"[INGESTION] Unexpected error loading {object_key}: {e}")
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
