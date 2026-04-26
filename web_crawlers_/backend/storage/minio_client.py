import os

from minio import Minio

client = Minio(
    endpoint=os.getenv("MINIO_ENDPOINT", "minio:9000"),
    access_key=os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
    secret_key=os.getenv("MINIO_SECRET_KEY", "minioadmin"),
    secure=False,
)


def save(bucket, name, path):
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    client.fput_object(bucket, name, path)
