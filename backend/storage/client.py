import os

import boto3
from dotenv import load_dotenv

caminho_env = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.env"))
load_dotenv(caminho_env)

_DEFAULT_S3_ENDPOINT_URL = "http://localhost:8333"


def get_s3_endpoint_url() -> str:
    """Return the S3-compatible endpoint used by backend containers.

    ``localhost`` is fine when running Python directly on the host, but it
    points back to the worker container under Docker Compose. Keep the default
    local-friendly and let Compose/Kubernetes inject the service DNS name.
    """
    return (
        os.getenv("S3_ENDPOINT_URL")
        or os.getenv("SEAWEEDFS_ENDPOINT_URL")
        or os.getenv("AWS_ENDPOINT_URL")
        or _DEFAULT_S3_ENDPOINT_URL
    )


def get_s3_public_endpoint_url() -> str:
    """Return the endpoint that browser-facing presigned URLs should use."""
    return (
        os.getenv("S3_PUBLIC_ENDPOINT_URL")
        or os.getenv("SEAWEEDFS_PUBLIC_ENDPOINT_URL")
        or get_s3_endpoint_url()
    )


def get_s3_client(*, endpoint_url: str | None = None):
    return boto3.client(
        "s3",
        # Aponta para a API S3 compativel (SeaweedFS/MinIO/AWS).
        endpoint_url=endpoint_url or get_s3_endpoint_url(),
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
        region_name=os.getenv("AWS_REGION"),
    )


def get_s3_public_client():
    """Client used only to sign URLs for browsers.

    Signing must happen with the same host the browser will request; rewriting
    a presigned URL after generation can invalidate the SigV4 signature.
    """
    return get_s3_client(endpoint_url=get_s3_public_endpoint_url())
