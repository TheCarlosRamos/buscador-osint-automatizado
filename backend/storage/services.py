import hashlib
import uuid
from datetime import datetime, timedelta

from storage.client import get_s3_client

# TODO(issue-#57): add verify_and_get_evidencia(storage_path) -> bytes that
# re-hashes on read and raises IntegrityError on mismatch with Evidence.sha256.

# O nome do bucket que vocês definiram
NOME_DO_BUCKET = "bucket-evidencias-pcdf"


def fazer_upload_evidencia(id_busca: int, nome_arquivo_original: str, arquivo_bytes: bytes) -> str:
    """
    Recebe um arquivo em bytes e o envia para o cofre do SeaweedFS.
    Retorna o caminho relativo que deve ser salvo no banco de dados.
    """
    s3 = get_s3_client()

    # 1. Extrai a extensão e cria um nome seguro e único
    extensao = nome_arquivo_original.split(".")[-1] if "." in nome_arquivo_original else "bin"
    nome_seguro = f"{uuid.uuid4().hex}.{extensao}"

    # 2. Monta o caminho relativo organizando por Busca
    caminho_storage = f"buscas/{id_busca}/evidencias/{nome_seguro}"

    # 3. Envia para o SeaweedFS
    # Usamos put_object passando os bytes brutos do arquivo
    s3.put_object(Bucket=NOME_DO_BUCKET, Key=caminho_storage, Body=arquivo_bytes)

    # 4. Devolve apenas a string do caminho relativo para a dupla da API salvar no banco
    return caminho_storage


def fazer_upload_dossier(
    id_busca: int, arquivo_bytes: bytes, nome_arquivo_original: str = "relatorio_final.pdf"
) -> dict:
    """
    Recebe o PDF final gerado do dossiê e o salva na pasta raiz da busca correspondente.
    Retorna um dicionário contendo o caminhoStorage e o hash criptográfico do arquivo.
    """
    s3 = get_s3_client()

    # 1. Calcula o Hash SHA-256 do arquivo na memória para garantir integridade jurídica
    hash_sha256 = hashlib.sha256(arquivo_bytes).hexdigest()

    # 2. Gera um nome de arquivo usando um pedaço do hash para ser único
    extensao = nome_arquivo_original.split(".")[-1] if "." in nome_arquivo_original else "pdf"
    nome_seguro = f"dossier_{hash_sha256[:8]}.{extensao}"

    # 3. Taxonomia exclusiva: separa o dossiê das evidências comuns
    caminho_storage = f"buscas/{id_busca}/dossier/{nome_seguro}"

    # Define o tempo de bloqueio (ex: 5 anos a partir de hoje)
    anos_retencao = 5
    data_expiracao = datetime.now() + timedelta(days=365 * anos_retencao)

    # 4. Envia para o SeaweedFS
    s3.put_object(
        Bucket=NOME_DO_BUCKET,
        Key=caminho_storage,
        Body=arquivo_bytes,
        ObjectLockMode="COMPLIANCE",  # Modo pericial
        ObjectLockRetainUntilDate=data_expiracao,  # Data de expiração
    )

    # 5. Retorna as duas informações essenciais que precisará salvar na tabela DOSSIER
    return {"caminho_storage": caminho_storage, "hash": hash_sha256}
