import os

import boto3
from dotenv import load_dotenv

caminho_env = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.env"))
load_dotenv(caminho_env)


def get_s3_client():
    return boto3.client(
        "s3",
        # Aponta porta 8333 do SeaweedFS em vez da Nuvem da Amazon
        endpoint_url="http://localhost:8333",
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
        region_name=os.getenv("AWS_REGION"),
    )
